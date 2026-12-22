"""试卷/作业照片的网页错题核对流程（R14/R18）。

``annotate`` 只在家长点击时把**已上传**的图片发给已配置模型，返回待核对草稿，
不预计算、不落库、不因为打开页面调用模型。``save`` 把家长逐题核对后的错题保存为
普通学习记录（category=学习进展、来源“错题照片核对”）；原作业反馈可手填并复用照片；没有已保存反馈时也可从同孩原作业直接手记（只挂原作业，不造反馈），
不判知识点、错因或掌握程度，后续订正/复测沿用既有学习记录链。
"""
import datetime as dt
import functools
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import time
import zlib
from pathlib import Path

import family_taxonomy
import family_wrong_questions as fwq


_TOPIC_INDEX = {'stamp': 0, 'by_name': {}, 'by_id': {}}


def _topic_text(value):
    return re.sub(r'\s+', '', str(value or '')).replace('（', '(').replace('）', ')')


def topic_index():
    """知识点树：名字→id 与 id→规范名（只认全等；加载失败给空表，调用方按原文本处理）。"""
    try:
        stamp = family_taxonomy.pack_status().get('sha') or 0
    except Exception:
        stamp = 0
    if stamp and stamp == _TOPIC_INDEX['stamp'] and _TOPIC_INDEX['by_name']:
        return _TOPIC_INDEX
    try:
        pack = family_taxonomy.load_pack()
        by_name, by_id = {}, {}
        for topic in pack.get('topics', []):
            by_name.setdefault(_topic_text(topic.get('name')), topic['id'])
            by_id[topic['id']] = topic.get('name', '')
        _TOPIC_INDEX.update(stamp=stamp or time.time(), by_name=by_name, by_id=by_id)
    except Exception:
        pass
    return _TOPIC_INDEX


def resolve_topic(hint):
    """把家长核对过的知识点文本解析成树里的 id 与规范名；认不出返回空 id，保留原文。"""
    text = _topic_text(hint)
    if not text:
        return '', ''
    index = topic_index()
    topic_id = index['by_name'].get(text, '')
    if not topic_id:
        return '', str(hint).strip()
    return topic_id, index['by_id'].get(topic_id, str(hint).strip())


TOPIC_SIDE = ('CREATE TABLE IF NOT EXISTS wrong_topics (record_id INTEGER PRIMARY KEY, topic_id TEXT NOT NULL DEFAULT \'\', '
              'name TEXT NOT NULL DEFAULT \'\', source TEXT NOT NULL DEFAULT \'model_hint\', created_at TEXT NOT NULL)')


def _ensure_topics(conn):
    conn.execute(TOPIC_SIDE)


HEX32 = re.compile(r'^[a-f0-9]{32}$')
DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')
BATCH_KEY = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
IMAGE_MIMES = {'image/jpeg', 'image/png', 'image/webp'}
ANNOTATE_TIMEOUT = 150
MAX_SAVE_ITEMS = 30
SOURCE = '错题照片核对'
AUDIO_MIMES = frozenset(('audio/wav', 'audio/mpeg', 'audio/mp4', 'audio/webm', 'audio/ogg'))
UNKNOWN_PREFIX = family_taxonomy.PENDING_PREFIX


SEGMENTS = ('题面：', '学生原答：', '可见订正/正确答案：', '家长备注：', '知识点（家长核对）：', '错误类型（家长核对）：',
            UNKNOWN_PREFIX, '家长从原作业直接记录', '家长对照原作答记录', '由照片标注生成', '家长人工记录', '家长人工选图记录',
            # 照片批次原错题的已标注行（family_photo_batch._save_questions 写入）
            '参考答案：', '判断依据：', '订正建议：', '不确定：', '原图：', '判断来源：',
            family_taxonomy.CORRECTED_PREFIX, family_taxonomy.VERDICT_PREFIX)
VERDICTS = {'wrong': family_taxonomy.STILL_WRONG, 'not_wrong': family_taxonomy.NOT_WRONG, 'keep': ''}


def apply_edits(note, question=None, answer=None, whole_note=None, verdict=None):
    """更正同一原记录的唯一规则（保存与重放判断共用）。改题面/原答/整段＝识别更正：标注识别已更正并回到待核，
    旧家长核定作废；verdict＝家长对待核的明确核定：keep 保留待核、wrong 仍是错题、not_wrong 识别误差不算错。
    都不是孩子订正，不新增作答、完成或掌握。"""
    if verdict is not None:
        lines = [x for x in note.split('\n') if not x.startswith(family_taxonomy.VERDICT_PREFIX)]
        if verdict == 'keep':
            if not any(x.startswith(UNKNOWN_PREFIX) for x in lines):
                lines.append(UNKNOWN_PREFIX + '家长核对后保留待核')
            return '\n'.join(lines)
        lines = [x for x in lines if not x.startswith(UNKNOWN_PREFIX)]
        lines.append(family_taxonomy.VERDICT_PREFIX + VERDICTS[verdict] + '（家长核对）')
        return '\n'.join(lines)
    merged = merge_note(note, question=question, answer=answer, whole_note=whole_note)
    lines = [x for x in merged.split('\n') if not x.startswith(family_taxonomy.VERDICT_PREFIX)]
    if not any(x.startswith(family_taxonomy.CORRECTED_PREFIX) for x in lines):
        lines.append(family_taxonomy.CORRECTED_PREFIX + '旧识别、旧知识点与AI判断只作历史，不算当前')
    if not any(x.startswith(UNKNOWN_PREFIX) for x in lines):
        lines.append(UNKNOWN_PREFIX + '识别已更正，待重新核对是否仍错')
    return '\n'.join(lines)



def merge_note(note, question=None, answer=None, whole_note=None):
    """服务端唯一正文合并：只替换唯一的题面/原答标注段，其余行原样保留；不能无歧义定位时要求整段编辑，不猜字段。"""
    if whole_note is not None:
        return whole_note.strip('\n')
    lines = note.split('\n')
    for prefix, value in (('题面：', question), ('学生原答：', answer)):
        if value is None:
            continue
        hits = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        if len(hits) != 1:
            raise WrongReviewError('原正文无法无歧义拆出“%s”，请改用整段编辑，原文不会被改动' % prefix[:-1], 409, 'whole_note_required')
        start = hits[0]
        # 无损：只有标注行后紧接已知标注段或正文结束，才能确定这一段就是该字段；其后若有无标签原话，
        # 无法证明属于哪一栏，一律要求整段编辑，不吞掉、不猜。
        if start + 1 < len(lines) and not lines[start + 1].startswith(SEGMENTS):
            raise WrongReviewError('“%s”后面还有未标注的原话，无法无损单独修改；请改用整段编辑，原文不会被改动' % prefix[:-1],
                                   409, 'whole_note_required')
        new = value.strip()
        if '\n' in new:
            raise WrongReviewError('%s请写成一行；多行内容请用整段编辑' % prefix[:-1], 400, 'whole_note_required')
        lines[start] = prefix + new
    return '\n'.join(lines)
FEEDBACK_KEYS = ('feedback_record_id', 'feedback_created', 'feedback_linked_at')
# 原图框题（wrong-notebook image-crop.ts 的 0–1 范围）只是原错题记录的窄元数据：原图、原作答版本与范围冻结在这里，
# records 的来源、附件与诊断依据不变；裁片只临时生成（浏览器放大图、“读这道题”时本机临时目录），不进 uploads/attachments。
REGION_KEYS = {'x', 'y', 'width', 'height', 'natural_width', 'natural_height'}
MIN_REGION_PX = 16
REGION_TABLE = ('CREATE TABLE IF NOT EXISTS wrong_regions (record_id INTEGER PRIMARY KEY, child_id TEXT NOT NULL, '
                'task_id TEXT NOT NULL, feedback_record_id INTEGER NOT NULL, feedback_created TEXT NOT NULL, '
                'upload_id TEXT NOT NULL, upload_sha256 TEXT NOT NULL, natural_w INTEGER NOT NULL, natural_h INTEGER NOT NULL, '
                'x REAL NOT NULL, y REAL NOT NULL, width REAL NOT NULL, height REAL NOT NULL, created TEXT NOT NULL)')
REGION_FIELDS = ('child_id', 'task_id', 'feedback_record_id', 'feedback_created', 'upload_id', 'upload_sha256',
                 'natural_w', 'natural_h', 'x', 'y', 'width', 'height')


class WrongReviewError(ValueError):
    def __init__(self, message, status=400, code='invalid_wrong_review'):
        super().__init__(message)
        self.status = status
        self.code = code


def _text(obj, key, limit, *, required=False, name=None, multiline=False):
    value = obj.get(key, '')
    if multiline and isinstance(value, str):
        # 与读图转写同一规则：段落换行保留（CRLF/CR→LF，Tab→空格），其他控制字符仍拒绝。
        value = value.replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
    if not isinstance(value, str) or any(ord(ch) < 32 and not (multiline and ch == '\n') or ord(ch) == 127 for ch in value):
        raise WrongReviewError('%s格式不正确' % (name or key))
    value = value.strip()
    if required and not value:
        raise WrongReviewError('请填写%s' % (name or key))
    if len(value) > limit:
        raise WrongReviewError('%s过长，请缩短后重试' % (name or key))
    return value


def _region(value, index, owner=None):
    """浏览器经 regionFromPoints 得到的范围：有限数字、落在图内且不小于最小像素；服务端不信任客户端。"""
    owner = owner or '第%d条错题的' % index
    if not isinstance(value, dict) or set(value) != REGION_KEYS:
        raise WrongReviewError('%s框选范围格式不正确' % owner)
    for key in REGION_KEYS:
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number):
            raise WrongReviewError('%s框选范围格式不正确' % owner)
    w, h = value['natural_width'], value['natural_height']
    if type(w) is not int or type(h) is not int or not (0 < w <= 65535 and 0 < h <= 65535):
        raise WrongReviewError('%s原图尺寸无法核对' % owner)
    x, y, width, height = (float(value[k]) for k in ('x', 'y', 'width', 'height'))
    if x < 0 or y < 0 or width <= 0 or height <= 0 or x + width > 1 + 1e-9 or y + height > 1 + 1e-9:
        raise WrongReviewError('%s框选超出原图范围' % owner)
    if width * w < MIN_REGION_PX or height * h < MIN_REGION_PX:
        raise WrongReviewError('%s框选太小，请框住整道题' % owner)
    return dict(x=x, y=y, width=width, height=height, natural_width=w, natural_height=h)


def _image_size(data, mime):
    """复用打印模块已有的 JPEG/PNG 头读取；不支持的格式返回 None，不猜尺寸。"""
    import family_print
    try:
        size = (family_print._jpeg(data) if mime == 'image/jpeg' else family_print._png(data) if mime == 'image/png' else None)
    except family_print.PrintError:
        return None
    return size[:2] if size else None


def _exif_orientation(data, mime):
    """原件自带的拍摄方向标记（EXIF 0x0112，1 为不旋转；没有标记按 1）。只读 JPEG 的 Exif 段和 PNG 的 eXIf 块，不解码图像；
    方向段读不懂返回 None，调用方按无法核对处理。"""
    def tiff(body):
        if len(body) < 8 or body[:2] not in (b'II', b'MM'):
            return None
        order = 'little' if body[:2] == b'II' else 'big'

        def number(start, size):
            return int.from_bytes(body[start:start + size], order)
        if number(2, 2) != 42 or number(4, 4) + 2 > len(body):
            return None
        ifd = number(4, 4)
        for index in range(number(ifd, 2)):
            entry = ifd + 2 + 12 * index
            if entry + 12 > len(body):
                return None
            if number(entry, 2) == 0x0112:
                value = number(entry + 8, 2)
                return value if number(entry + 2, 2) == 3 and number(entry + 4, 4) == 1 and 1 <= value <= 8 else None
        return 1
    if mime == 'image/png':
        pos, pixels_seen = 8, False
        while pos + 12 <= len(data):
            size, kind = int.from_bytes(data[pos:pos + 4], 'big'), data[pos + 4:pos + 8]
            if kind == b'eXIf':
                value = tiff(data[pos + 8:pos + 8 + size])
                # 图像数据之后的 eXIf：实测 Chromium 与 macOS 都不按它转向，与本机转正会不一致；不是 1 就无法核对
                return value if not pixels_seen or value == 1 else None
            if kind == b'IEND':
                return 1
            pixels_seen = pixels_seen or kind == b'IDAT'
            pos += size + 12
        return None
    if mime == 'image/jpeg':
        pos = 2
        while pos < len(data) and data[pos] == 0xFF:
            while pos < len(data) and data[pos] == 0xFF:
                pos += 1
            if pos >= len(data):
                break
            marker = data[pos]
            pos += 1
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                continue
            if marker in (0xD9, 0xDA):  # 图像数据或文件结束之前没有 Exif：没有方向标记
                return 1
            if pos + 2 > len(data):
                return None
            length = int.from_bytes(data[pos:pos + 2], 'big')
            if length < 2 or pos + length > len(data):
                return None
            if marker == 0xE1 and data[pos + 2:pos + 8] == b'Exif\x00\x00':
                return tiff(data[pos + 8:pos + length])
            pos += length
        return None
    return None


# “读这道题”的本机裁片（AC13）：模型只收家长在显示画面上框出的这一题像素。原像素按原件自己的方向标记（网页与 Mac 都按它显示）
# 在本机逐步转正，再按同一框裁出，只留像素块存成新的 PNG；不带原照片的 Exif/XMP 或框外像素。用 macOS 自带 sips，
# 在既有受限子进程（bounded_process：无 shell、只给 PATH、限时、输出有界、失败整组结束）里执行。任何一步不成立都不发请求，
# 也绝不改发整张原图；原件字节、框和记录都不改，临时目录随用随删。
SIPS = '/usr/bin/sips'
CROP_SECONDS = 20  # 所有 sips 步骤合计；1200万像素照片实测约1秒
CROP_MAX_PIXELS = 100_000_000  # 文件头声明的像素上限：20MiB 内的实际照片都在其下，挡住小文件声明巨幅、解码耗尽内存
# Exif 方向 → 把原像素转成显示方向的逐步操作（旋转按顺时针）。每步单独调用一次 sips：同一条命令里同时给旋转与翻转时，
# 实际执行先后与参数顺序不一致（实测“-r 90 -f horizontal”得到的是反向转置），不能合并。
ORIENT_STEPS = {1: (), 2: (('-f', 'horizontal'),), 3: (('-r', '180'),), 4: (('-f', 'vertical'),),
                5: (('-r', '90'), ('-f', 'horizontal')), 6: (('-r', '90'),),
                7: (('-r', '90'), ('-f', 'vertical')), 8: (('-r', '270'),)}
PIXEL_CHUNKS = frozenset((b'IHDR', b'PLTE', b'tRNS', b'IDAT', b'IEND'))
TEXT_CHUNKS = frozenset((b'tEXt', b'zTXt', b'iTXt'))
MAX_TEXT_CHUNK = 1 << 20
_ORIENTATION_CLAIM = re.compile(rb'(?<!/)(?:tiff|exif):Orientation')  # 元素开头或属性；结束标签 </tiff:Orientation> 不算
_ORIENTATION_VALUE = re.compile(rb'\s*(?:=\s*["\']\s*([0-9]{1,2})\s*["\']|>\s*([0-9]{1,2})\s*<)')
READ_UNVERIFIED = '这张照片的显示方向或尺寸与框选对不上，按框读取可能读到别处，没有读取；请对照放大图手填，原图和框都保留'
READ_CROP_FAILED = '这一框没能在本机按显示方向裁出，没有读取（整张原图也不会发出）；请对照放大图手填，原图和框都保留'


def _png_chunks(data):
    """PNG 各块的 (类型, 起, 止)，到 IEND 为止；结构读不懂返回 None。不解码像素。"""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    found, pos = [], 8
    while pos + 12 <= len(data):
        end = pos + 12 + int.from_bytes(data[pos:pos + 4], 'big')
        if end > len(data):
            return None
        found.append((data[pos + 4:pos + 8], pos, end))
        if found[-1][0] == b'IEND':
            return found
        pos = end
    return None


def _jpeg_segments(data):
    """JPEG 图像数据之前的各段 (标记, 段起, 内容起, 止)：段起含 0xFF 与填充字节；SOS 为最后一项、止于文件末尾。读不懂返回 None。"""
    if data[:2] != b'\xff\xd8':
        return None
    found, pos = [], 2
    while pos < len(data):
        if data[pos] != 0xFF:
            return None
        start = pos
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            return None
        marker = data[pos]
        pos += 1
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:
            found.append((marker, start, pos, pos))
            continue
        if marker == 0xD9 or pos + 2 > len(data):
            return None
        length = int.from_bytes(data[pos:pos + 2], 'big')
        if length < 2 or pos + length > len(data):
            return None
        if marker == 0xDA:
            found.append((marker, start, pos + 2, len(data)))
            return found
        found.append((marker, start, pos + 2, pos + length))
        pos += length
    return None


def _orientation_claims(data, mime):
    """Exif 以外另记的方向（XMP 的 tiff:/exif:Orientation）。实测 macOS 系统解码（Mac 端显示）会按 PNG 里的 XMP 方向转，
    Chromium 不会：与 Exif 方向不一致时两端家长看到的可能是不同的一面，调用方据此不读。返回声明过的全部方向值；读不懂返回 None。"""
    texts = []
    if mime == 'image/png':
        chunks = _png_chunks(data)
        if chunks is None:
            return None
        for kind, start, end in chunks:
            if kind not in TEXT_CHUNKS:
                continue
            _, sep, rest = data[start + 8:end - 4].partition(b'\x00')
            if not sep:
                return None
            compressed = kind == b'zTXt'
            if kind == b'zTXt':
                rest = rest[1:]
            elif kind == b'iTXt':  # 压缩标记、压缩方法、语言\0、译名\0、正文
                fields = rest[2:].split(b'\x00', 2)
                if len(rest) < 2 or len(fields) != 3:
                    return None
                compressed, rest = rest[:1] == b'\x01', fields[2]
            if compressed:
                inflater = zlib.decompressobj()
                try:
                    rest = inflater.decompress(rest, MAX_TEXT_CHUNK)
                except zlib.error:
                    return None
                if inflater.unconsumed_tail:
                    return None
            texts.append(rest)
    elif mime == 'image/jpeg':
        segments = _jpeg_segments(data)
        if segments is None:
            return None
        texts = [data[body:end] for marker, start, body, end in segments
                 if 0xE0 <= marker <= 0xEF and data[body:body + 6] != b'Exif\x00\x00']
    else:
        return None
    claims = []
    for text in texts:
        for hit in _ORIENTATION_CLAIM.finditer(text):
            value = _ORIENTATION_VALUE.match(text, hit.end())
            if value is None:
                return None
            claims.append(int(value.group(1) or value.group(2)))
    return tuple(claims)


def _decode_copy(data, mime):
    """交给 sips 解码的临时副本：去掉可能带方向的元数据（JPEG 全部 APP1 段即 Exif/XMP；PNG 的 eXIf 与文字块），其余字节原样。
    方向只由已核对的标记决定、由本机逐步转正，sips 不会再按标记自己转一次。读不懂返回 None。"""
    if mime == 'image/png':
        chunks = _png_chunks(data)
        return None if chunks is None else data[:8] + b''.join(
            data[start:end] for kind, start, end in chunks if kind != b'eXIf' and kind not in TEXT_CHUNKS)
    if mime == 'image/jpeg':
        segments = _jpeg_segments(data)
        return None if segments is None else data[:2] + b''.join(
            data[start:end] for marker, start, body, end in segments if marker != 0xE1)
    return None


def _png_size(path):
    with open(path, 'rb') as handle:
        head = handle.read(24)
    if len(head) != 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
        return None
    return int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')


def _region_crop(data, mime, orientation, display, region):
    """本机裁出家长框出的这一题：原像素按方向标记逐步转到显示方向（核对转正后正是显示宽高），再按同一框裁出
    （显示坐标，框边向外取整：只会多含、不会少含框内内容，且一定在图内），只留像素块（IHDR/PLTE/tRNS/IDAT/IEND）。
    返回 ``{'data','mime'}``；任何一步不成立就抛错不读，不改发整张原图。"""
    from family_wechat_media import MediaError, bounded_process, validate_png
    width, height = display

    def edge(value, size, rounding):
        return min(size, max(0, rounding(round(value * size, 6))))
    left, top = edge(region['x'], width, math.floor), edge(region['y'], height, math.floor)
    right, bottom = edge(region['x'] + region['width'], width, math.ceil), edge(region['y'] + region['height'], height, math.ceil)
    source = _decode_copy(data, mime)
    if (source is None or orientation not in ORIENT_STEPS or right - left < 1 or bottom - top < 1
            or width * height > CROP_MAX_PIXELS):
        raise WrongReviewError(READ_CROP_FAILED, 409, 'wrong_read_crop_failed')
    deadline = time.monotonic() + CROP_SECONDS

    def sips(args, source_path, target):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MediaError('process_timeout')
        bounded_process([SIPS, *args, str(source_path), '--out', str(target)], {'PATH': '/usr/bin:/bin'}, remaining, 4096)
    png = None
    try:
        with tempfile.TemporaryDirectory(prefix='family-wrong-read-') as directory:
            folder = Path(directory)
            current = folder / ('source.png' if mime == 'image/png' else 'source.jpg')
            with os.fdopen(os.open(current, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as handle:
                handle.write(source)
            steps = list(ORIENT_STEPS[orientation]) or [()]
            steps[0] = ('-s', 'format', 'png') + steps[0]
            for index, step in enumerate(steps):
                target = folder / ('display-%d.png' % index)
                sips(step, current, target)
                current = target
            if _png_size(current) == (width, height):
                sips(('-c', str(bottom - top), str(right - left), '--cropOffset', str(top), str(left)), current, folder / 'crop.png')
                chunks = (folder / 'crop.png').read_bytes()
                kept = _png_chunks(chunks)
                if kept is not None:
                    png = chunks[:8] + b''.join(chunks[start:end] for kind, start, end in kept if kind in PIXEL_CHUNKS)
        size = validate_png(png) if png is not None else None
    except (OSError, MediaError):
        size = None
    if size is None or (size['width'], size['height']) != (right - left, bottom - top):
        raise WrongReviewError(READ_CROP_FAILED, 409, 'wrong_read_crop_failed')
    return dict(data=png, mime='image/png')


@functools.lru_cache(maxsize=64)
def _file_sha256(path, mtime_ns, size):
    return hashlib.sha256(pathlib_read(path)).hexdigest()


def pathlib_read(path):
    with open(path, 'rb') as handle:
        return handle.read()


def read_regions(app, c, records, names):
    """只读：表存在才附带范围；原孩子/事项/原作答版本/原图任一变化即为旧依据，不移挂、不写回。"""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wrong_regions'").fetchone():
        return
    by_id = {r['id']: r for r in records}
    profile_ids = {p['name']: p['id'] for p in app.profiles(c)}
    for row in c.execute('SELECT * FROM wrong_regions ORDER BY record_id'):
        record = by_id.get(row['record_id'])
        if record is None:
            continue
        feedback = by_id.get(row['feedback_record_id'])
        path = app.DATA / 'uploads' / row['upload_id']
        try:
            stat = path.stat()
            same_file = not path.is_symlink() and _file_sha256(str(path), stat.st_mtime_ns, stat.st_size) == row['upload_sha256']
        except OSError:
            same_file = False
        if row['feedback_record_id'] == 0 and not row['task_id']:
            # 没有原作业的人工照片题：同孩子、原件字节未变且仍附在这条原记录上，范围才是当前。
            current = bool(same_file and record['source'] == SOURCE and not record['linked_task_id']
                           and record['related_record_id'] is None
                           and profile_ids.get(names.get(record['child'], record['child'])) == row['child_id']
                           and row['upload_id'] in record['attachments'])
        else:
          current = bool(
            feedback is not None and same_file
            and profile_ids.get(names.get(record['child'], record['child'])) == row['child_id']
            and profile_ids.get(names.get(feedback['child'], feedback['child'])) == row['child_id']
            and record['related_record_id'] == row['feedback_record_id'] and record['linked_task_id'] == row['task_id']
            and record['source'] == SOURCE and feedback['created'] == row['feedback_created']
            and row['upload_id'] in feedback['attachments']
            and (feedback['source'] == '事项:' + row['task_id'] or feedback['linked_task_id'] == row['task_id']))
        record['wrong_region'] = dict(upload_id=row['upload_id'], feedback_record_id=row['feedback_record_id'],
                                      task_id=row['task_id'], x=row['x'], y=row['y'], width=row['width'], height=row['height'],
                                      natural_width=row['natural_w'], natural_height=row['natural_h'], current=current)


class Store:
    def __init__(self, app):
        self.app = app

    def _image_row(self, c, ident):
        if not isinstance(ident, str) or not HEX32.fullmatch(ident):
            raise WrongReviewError('原件编号无法核对')
        row = c.execute('SELECT id,name,size,mime FROM uploads WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise WrongReviewError('照片原件不存在，请重新上传：' + ident[:8])
        if row['mime'] not in IMAGE_MIMES:
            raise WrongReviewError('只支持 JPG、PNG 或 WebP 照片：%s' % row['name'])
        path = self.app.DATA / 'uploads' / ident
        if path.is_symlink() or not path.is_file():
            raise WrongReviewError('照片原件文件不可读取：%s' % row['name'])
        return row, path

    def _audio_row(self, c, ident):
        """口述原音：只认已上传的纯音频原件，随记录保留，不在此转写。"""
        if not isinstance(ident, str) or not HEX32.fullmatch(ident):
            raise WrongReviewError('录音原件编号无法核对')
        row = c.execute('SELECT id,name,size,mime FROM uploads WHERE id=?', (ident,)).fetchone()
        if row is None or row['mime'] not in AUDIO_MIMES:
            raise WrongReviewError('录音原件不存在或不是音频，请重新上传')
        path = self.app.DATA / 'uploads' / ident
        if path.is_symlink() or not path.is_file():
            raise WrongReviewError('录音原件文件不可读取：%s' % row['name'])
        return row

    def annotate(self, obj):
        """请求级标注：读取已上传照片字节，调用模型并把照片信息挂回每页结果。"""
        if not isinstance(obj, dict):
            raise WrongReviewError('请求格式不正确')
        attachments = obj.get('attachments')
        if not isinstance(attachments, list) or not 1 <= len(attachments) <= fwq.MAX_IMAGES:
            raise WrongReviewError('每次选择1到%d张照片' % fwq.MAX_IMAGES)
        if len(attachments) != len(set(attachments)):
            raise WrongReviewError('同一张照片不要重复选择')
        subject_hint = _text(obj, 'subject_hint', fwq.LIMITS['subject'])
        evidence = obj.get('evidence', False)
        if type(evidence) is not bool:
            raise WrongReviewError('读图证据选项不正确')
        child = _text(obj, 'child', 100)
        images = []
        metas = []
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            if child:
                names = set(self.app.child_names(c).values())
                if child not in names:
                    raise WrongReviewError('请先选择孩子')
            total = 0
            for ident in attachments:
                row, path = self._image_row(c, ident)
                data = path.read_bytes()
                if not data:
                    raise WrongReviewError('照片为空：%s' % row['name'])
                total += len(data)
                if total > self.app.family_llm.MAX_INPUT:
                    raise WrongReviewError('照片合计超过20MiB，请减少张数')
                images.append(dict(data=data, mime=row['mime']))
                metas.append(dict(id=row['id'], name=row['name'],
                                  url='/upload/' + row['id'], mime=row['mime']))
        draft = fwq.annotate_pages(images, subject_hint=subject_hint,
                                   timeout=ANNOTATE_TIMEOUT, evidence=evidence)
        if len(draft['pages']) != len(metas):
            raise WrongReviewError('标注页数与照片不一致，请重试')
        for page, meta in zip(draft['pages'], metas):
            page['attachment'] = meta
        draft['subject_hint'] = subject_hint
        return draft

    def read_region(self, obj):
        """记一笔框出的一道题（AC13）：家长明确点“读这道题”时读这一框，题面/孩子原答/批改分开成可改草稿。
        只读不写：不建记录、不另存原件或裁片、不判对错。先核同一组原件守卫——已上传的这张照片、同一框选规则、
        还没归到任何记录（不读别的记录或别的孩子的照片）、方向标记读得懂且 Exif 与 XMP 不矛盾、框所记尺寸正是按方向转正后的
        显示宽高（网页与 Mac 都按显示画面记框）——再在本机按显示方向裁出这一框，只把裁片发一次模型请求；
        裁不出就不读，不改发整张原图；失败不自动重试。"""
        if not isinstance(obj, dict) or set(obj) != {'child', 'attachment', 'region'}:
            raise WrongReviewError('请求格式不正确')
        child = _text(obj, 'child', 100, required=True, name='孩子')
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            if child not in set(self.app.child_names(c).values()):
                raise WrongReviewError('请选择孩子')
            row, path = self._image_row(c, obj['attachment'])
            region = _region(obj['region'], 1, '这道题的')
            if c.execute('SELECT 1 FROM records WHERE attachments LIKE ? LIMIT 1', ('%' + row['id'] + '%',)).fetchone():
                raise WrongReviewError('这张照片已在一条记录里，“读这道题”只读刚选的新照片；已保存的请在列表里“改识别”核对',
                                       409, 'wrong_read_foreign_photo')
            data = path.read_bytes()
        if not data or len(data) > self.app.family_llm.MAX_INPUT:
            raise WrongReviewError('照片为空或超过20MiB，没有读取')
        size = _image_size(data, row['mime'])
        if size is None:
            raise WrongReviewError('这张照片的格式无法与原件核对位置，没有读取；请对照放大图手填，原图和框都保留', 409, 'wrong_read_unverified')
        orientation, claims = _exif_orientation(data, row['mime']), _orientation_claims(data, row['mime'])
        display = None
        if orientation is not None and claims is not None and all(claim == orientation for claim in claims):
            display = size if orientation <= 4 else size[::-1]
        # 网页（Chromium 实测）与 Mac（NSImage/NSBitmapImageRep 实测）都按方向标记显示、记的自然尺寸是转正后的宽高；
        # 框所记尺寸必须正是它，否则无法确定家长框的是哪一面，不读。
        if display is None or (region['natural_width'], region['natural_height']) != display:
            raise WrongReviewError(READ_UNVERIFIED, 409, 'wrong_read_unverified')
        crop = _region_crop(data, row['mime'], orientation, display, region)
        read = fwq.read_region(crop, timeout=ANNOTATE_TIMEOUT)
        return dict(ok=True, attachment=row['id'], region=region, **read)

    def _window(self, days):
        if isinstance(days, str) and days == 'all':
            return None, dt.date.today()
        try:
            span = int(str(days))
        except (TypeError, ValueError):
            raise ValueError('时间窗口请用 7、30、90 或 all')
        if not 1 <= span <= 3650:
            raise ValueError('时间窗口请用 7、30、90 或 all')
        today = dt.date.today()
        return (today - dt.timedelta(days=span - 1)).isoformat(), today

    def _side_map(self, c):
        """record_id → (topic_id, 规范名)；侧表不存在时给空表（老库照常按原文聚合）。"""
        try:
            return {row['record_id']: (row['topic_id'], row['name'])
                    for row in c.execute('SELECT record_id,topic_id,name FROM wrong_topics')}
        except sqlite3.OperationalError:
            return {}

    def topics(self, days='30'):
        """按知识点汇总错题（窗口内）：只读，不改任何数据。"""
        start, today = self._window(days)
        line = re.compile(r'知识点（家长核对）：([^\n]+)')
        buckets = {}
        pending = 0
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            sql = ("SELECT id,day,subject,title,note,related_record_id,followup_kind FROM records "
                   "WHERE source='错题照片核对' AND day<=?")
            args = [today.isoformat()]
            if start:
                sql += " AND day>=?"
                args.append(start)
            rows = c.execute(sql + " ORDER BY day,id", args).fetchall()
            follow_rows = c.execute(
                "SELECT related_record_id, followup_kind, note FROM records WHERE related_record_id IS NOT NULL "
                "AND followup_kind IN ('订正','复测','独立复测') ORDER BY id").fetchall()
            fixed = {row['related_record_id'] for row in follow_rows}
            review = {}
            for row in follow_rows:
                kind = row['followup_kind']
                note = row['note'] or ''
                if kind in ('复测', '独立复测'):
                    if '复核结果：错' in note or '两项检查不一致' in note:
                        review[row['related_record_id']] = 'failed'
                    elif '复核结果：对' in note:
                        review[row['related_record_id']] = 'passed'
                elif review.get(row['related_record_id']) is None:
                    review[row['related_record_id']] = 'corrected'
            side = self._side_map(c)
        for row in rows:
            if family_taxonomy.pending_reason(row['note']):
                continue  # 待核（未判定）不计答错、知识点或复习
            stale = family_taxonomy.topics_stale(row['note'])  # 识别更正过：旧知识点提示只作历史
            topic_id, name = ('', '') if stale else side.get(row['id'], ('', ''))
            if not name and not stale:
                match = line.search(row['note'] or '')
                name = match.group(1).strip() if match else ''
                if name:
                    topic_id = topic_index()['by_name'].get(_topic_text(name), '')
            if not name:
                pending += 1
                continue
            key = ('id:' + topic_id) if topic_id else ('name:' + _topic_text(name))
            item = buckets.get(key)
            if item is None:
                item = buckets[key] = dict(name=name, topic_id=topic_id, items=0, days={}, open=0)
            item['items'] += 1
            open_now = row['id'] not in fixed
            verdict = 'open' if open_now else review.get(row['id'], 'corrected')
            if verdict == 'passed':
                item['passed'] = item.get('passed', 0) + 1
            elif verdict == 'failed':
                item['failed'] = item.get('failed', 0) + 1
            item['days'].setdefault(row['day'], [0, 0.0])
            item['days'][row['day']][0] += 1
            item['days'][row['day']][1] += (1.0 if verdict == 'open' else
                                            0.3 if verdict == 'passed' else
                                            1.2 if verdict == 'failed' else 0.7)
            if open_now:
                item['open'] += 1
        out = []
        for item in buckets.values():
            score = 0.0
            for day, (count, weight) in item['days'].items():
                age = (today - dt.date.fromisoformat(day)).days
                recent = 1.0 if age <= 7 else 0.7 if age <= 14 else 0.4 if age <= 30 else 0.2
                strength = count if count < 1 else min(1 + 0.5 * (count - 1), 2)
                score += recent * strength * (weight / count)
            last_day = max(item['days'])
            times = len(item['days'])
            passed = item.get('passed', 0)
            failed = item.get('failed', 0)
            out.append(dict(name=item['name'], topic_id=item['topic_id'], items=item['items'], days=times,
                            last_day=last_day, open=item['open'], passed=passed, failed=failed,
                            score=round(score + 1e-9, 2),
                            weak=(times >= 2 or item['items'] >= 3) and not (failed == 0 and passed and not item['open'])))
        out.sort(key=lambda topic: (not topic['weak'], -topic['score'], topic['last_day'], topic['name']))
        for topic in out:
            if topic['failed'] and not topic['open']:
                topic['tier'] = '再练一次'
            elif topic['days'] >= 3 or topic['score'] >= 3:
                topic['tier'] = '反复错'
            elif topic['passed'] and not topic['open']:
                topic['tier'] = '已稳住'
            else:
                topic['tier'] = '要留意'
            span_text = '全部' if start is None else '近 %d 天' % self._span(days)
            if topic['open']:
                tail = '，还有 %d 题没订正' % topic['open']
            elif topic['failed']:
                tail = '，再试时没做对，需要再练'
            elif topic['passed']:
                tail = '，独立再做新题时做对了'
            else:
                tail = '，都已订正'
            topic['reason'] = '%s错了 %d 次（%d 题），最近一次 %s%s' % (
                span_text, topic['days'], topic['items'], topic['last_day'][5:], tail)
        return dict(days=days, window=dict(start=start, today=today.isoformat()),
                    topics=out, pending=dict(count=pending))

    def advice(self, days='30', limit=3):
        """薄弱点的可执行建议：每条带证据与一个明确动作（只读）。"""
        try:
            want = int(str(limit))
        except (TypeError, ValueError):
            raise ValueError('建议条数请用 1 到 5')
        if not 1 <= want <= 5:
            raise ValueError('建议条数请用 1 到 5')
        rollup = self.topics(days)
        weak = [row for row in rollup['topics'] if row['weak']][:want]
        out = []
        for topic in weak:
            items = self.topic_items(topic['topic_id'] or topic['name'], days)['items']
            sample = items[0] if items else None
            if topic.get('failed') and not topic['open']:
                action, headline = 'retest', '再试没做对：再找一道新题试试'
            elif topic['open']:
                action, headline = 'correct', '先订正：还有 %d 题没订正' % topic['open']
            elif topic.get('passed') and topic['score'] < 2:
                action, headline = 'review', '已独立做对：把复习放到这周，隔两天再看一次'
            elif topic['score'] >= 3:
                action, headline = 'retest', '反复错：明天用同类型 3 题复测'
            else:
                action, headline = 'practice', '再练：找 5 题同类型练一遍'
            out.append(dict(name=topic['name'], topic_id=topic['topic_id'], days=topic['days'],
                            items=topic['items'], open=topic['open'], score=topic['score'],
                            passed=topic.get('passed', 0), failed=topic.get('failed', 0),
                            tier=topic['tier'], reason=topic['reason'], action=action, headline=headline,
                            sample=dict(id=sample['id'], label=sample['label'], day=sample['day'],
                                        text=(sample['text'] or '')[:80]) if sample else None))
        return dict(days=days, window=rollup['window'], advice=out, pending=rollup['pending'])

    @staticmethod
    def _variants(text, topic_name):
        """同一道算式题的变式：只换数字，运算与量级不变；按与原题的距离排序。"""
        found = re.search(r'(\d{1,3})\s*([+\-×x*÷/／])\s*(\d{1,3})', str(text or ''))
        if not found:
            return []
        left, op, right = int(found.group(1)), found.group(2), int(found.group(3))
        limit = 100 if '100以内' in topic_name else 20 if '20以内' in topic_name else 10 if '10以内' in topic_name else 20
        made = []
        if op == '+':
            for a in range(1, limit):
                for b in range(1, limit + 1 - a):
                    made.append(('%d + %d = ?' % (a, b), a + b, abs(a - left) + abs(b - right)))
        elif op in ('-', '−'):
            for a in range(1, limit + 1):
                for b in range(1, a):
                    made.append(('%d - %d = ?' % (a, b), a - b, abs(a - left) + abs(b - right)))
        elif op in ('×', 'x', '*'):
            for a in range(2, 10):
                for b in range(2, 10):
                    made.append(('%d × %d = ?' % (a, b), a * b, abs(a - left) + abs(b - right)))
        elif op in ('÷', '/', '／'):
            for b in range(2, 10):
                for answer in range(1, 10):
                    made.append(('%d ÷ %d = ?' % (b * answer, b), answer, abs(answer - left) + abs(b - right)))
        made.sort(key=lambda row: (row[2], row[0]))
        original = '%d %s %d = ?' % (left, op, right)
        return [(question, answer) for question, answer, _ in made if question != original]

    def drill(self, name, count='5', days='30'):
        """同一个知识点出几道变式练习（本地生成，不调用模型，不需要联网）。"""
        try:
            want = int(str(count))
        except (TypeError, ValueError):
            raise ValueError('练习题数量请用 1 到 10')
        if not 1 <= want <= 10:
            raise ValueError('练习题数量请用 1 到 10')
        view = self.topic_items(name, days)
        seeds = [item for item in view['items'] if self._variants(item['text'], view['name'])]
        if not seeds:
            raise WrongReviewError('这个知识点的题面里还没有可改写的算式，暂时出不了变式题', 409, 'drill_unavailable')
        out, seen = [], set()
        for seed in seeds:
            for question, answer in self._variants(seed['text'], view['name']):
                if question in seen:
                    continue
                seen.add(question)
                out.append(dict(question=question, answer=answer, seed=seed['label'] or '', day=seed['day']))
                if len(out) >= want:
                    break
            if len(out) >= want:
                break
        if not out:
            raise WrongReviewError('这个知识点暂时凑不出不同的变式题', 409, 'drill_unavailable')
        return dict(name=view['name'], topic_id=view['topic_id'], count=len(out), items=out)

    def review(self, obj):
        """把一条薄弱知识点排进复习（单次家庭安排，幂等）。"""
        child = _text(obj, 'child', 100, required=True, name='孩子')
        day = _text(obj, 'day', 10, required=True, name='日期')
        if not DAY.fullmatch(day):
            raise WrongReviewError('日期格式不正确')
        name = _text(obj, 'topic', 120, name='知识点')
        key = _text(obj, 'request_key', 64, name='提交标识')
        if not name:
            raise WrongReviewError('请选择要排进复习的知识点')
        if not BATCH_KEY.fullmatch(key):
            raise WrongReviewError('提交标识格式不正确')
        weak = {row['name']: row for row in self.advice(obj.get('days', '30'), 5)['advice']}
        row = weak.get(name) or next((item for item in weak.values() if item['topic_id'] and item['topic_id'] == name), None)
        if row is None:
            raise WrongReviewError('这个知识点最近没有待处理的错题，暂时不用排复习', 409, 'wrong_topic_absent')
        start = _text(obj, 'start_time', 5) or '19:30'
        try:
            begin = dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(start))
        except ValueError:
            raise WrongReviewError('开始时间格式不正确')
        end = (begin + dt.timedelta(minutes=20)).strftime('%H:%M')
        ident = hashlib.sha256(('wrong-review:' + key + ':' + (row['topic_id'] or row['name'])).encode()).hexdigest()[:32]
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            owner = next((p['id'] for p in self.app.profiles(c) if p['name'] == child), '')
        if not owner:
            raise WrongReviewError('请选择孩子')
        note = '来自错题本：%s。%s。' % (row['reason'], row['headline'])
        body = dict(id=ident, version=0, child_ids=[owner], title='复习：' + row['name'], category='study',
                    day=day, start_time=start, end_time=end, location='', note=note,
                    status='confirmed', repeat='none', until='', repeat_days=[], extra_times=[])
        event = self.app.calendar_store().save(body)
        return dict(ok=True, event=dict(id=event['id'], day=event['day'], start_time=event['start_time'],
                                        end_time=event['end_time'], title=event['title'],
                                        existing=bool(event.get('updated') and event['updated'] != event.get('created'))),
                    topic=dict(name=row['name'], topic_id=row['topic_id']), note=note)

    @staticmethod
    def _span(days):
        try:
            return int(str(days))
        except (TypeError, ValueError):
            return 0

    def topic_items(self, name, days='30'):
        """一道知识点下的错题清单（只读）。name 可以是知识点 id，也可以是保存时的文本。"""
        start, today = self._window(days)
        raw = str(name or '').strip()
        if not raw:
            raise ValueError('请填写知识点')
        topic_id = raw if raw in topic_index()['by_id'] else ''
        if not topic_id:
            topic_id = topic_index()['by_name'].get(_topic_text(raw), '')
        display = topic_index()['by_id'].get(topic_id, raw)
        line = re.compile(r'知识点（家长核对）：' + re.escape(display) + r'\s*$', re.M)
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            sql = ("SELECT id,day,subject,title,note FROM records WHERE source='错题照片核对'"
                   " AND day<=?" + (" AND day>=?" if start else "") + " ORDER BY day DESC,id DESC")
            args = [today.isoformat()] + ([start] if start else [])
            rows = c.execute(sql, args).fetchall()
            side = self._side_map(c)
            fixed = {row['related_record_id'] for row in c.execute(
                "SELECT DISTINCT related_record_id FROM records WHERE related_record_id IS NOT NULL "
                "AND followup_kind IN ('订正','复测','独立复测')")}
        picked = []
        for row in rows:
            # 与错题汇总同一当前依据：待核/家长核定不算错不计；识别更正过的旧知识点提示只作历史，不进当前样题/建议/变式。
            if family_taxonomy.pending_reason(row['note']) or family_taxonomy.topics_stale(row['note']):
                continue
            saved_id, saved_name = side.get(row['id'], ('', ''))
            hit = (topic_id and saved_id == topic_id) or (not topic_id and saved_name == display)
            if not hit and line.search(row['note'] or ''):
                hit = True
            if hit:
                picked.append(row)
        items = []
        for row in picked:
            title = row['title'] or ''
            label = title.split('：', 1)[1] if '：' in title else ''
            text = ''
            for step in (row['note'] or '').split('\n'):
                if step.startswith('题面：'):
                    text = step[3:]
                    break
            items.append(dict(id=row['id'], day=row['day'], subject=row['subject'], title=title,
                              label=label, text=text, open=row['id'] not in fixed))
        return dict(name=display, topic_id=topic_id, days=days, items=items,
                    open=sum(1 for item in items if item['open']), count=len(items))

    def followup(self, obj):
        """家长记一条订正或复测：写成跟进记录，并让这条错题在汇总里变成已处理。"""
        if not isinstance(obj, dict):
            raise WrongReviewError('请求格式不正确')
        ident = obj.get('record_id')
        if type(ident) is not int or not 0 < ident <= 9223372036854775807:
            raise WrongReviewError('记录编号不正确')
        kind = obj.get('kind')
        if kind not in ('correction', 'review'):
            raise WrongReviewError('跟进类型不正确')
        request_key = _text(obj, 'request_key', 128, required=True, name='提交标识')
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            row = c.execute("SELECT id,child,subject,day,title FROM records WHERE id=? AND source='错题照片核对'",
                            (ident,)).fetchone()
            if row is None:
                raise WrongReviewError('找不到这条错题', 404, 'wrong_unknown')
            known = self.app.profiles(c)
            child = next((item['name'] for item in known if item['id'] == row['child']), '') or \
                next((item['name'] for item in known if item['name'] == row['child']), '')
            if not child:
                raise WrongReviewError('请选择孩子')
        day = _text(obj, 'day', 10) or dt.date.today().isoformat()
        if not DAY.fullmatch(day):
            raise WrongReviewError('日期格式不正确')
        note = _text(obj, 'note', 1000, name='说明', multiline=True)
        subject = (row['subject'] or '').strip()
        label = (row['title'] or '').split('：', 1)[1] if '：' in (row['title'] or '') else ''
        if kind == 'correction':
            title = (subject + '订正' if subject else '订正') + ('：' + label if label else '')
            source, follow = '错题订正', '订正'
        else:
            title = (subject + '复测' if subject else '复测') + ('：' + label if label else '')
            source, follow = '错题复习', '复测'
        body = dict(child=child, day=day, category='学习进展', subject=subject, title=title,
                    note=note or ('家长记：这道题已订正。' if kind == 'correction' else '家长记：这道题复测过了。'),
                    source=source, related_record_id=ident, followup_kind=follow,
                    request_key=request_key)
        result = self.app.save_record(body)
        return dict(ok=True, record_id=(result or {}).get('id', ''), kind=kind, day=day)

    def correct(self, obj):
        """识别更正（不是孩子订正）：在同一条人工/照片错题记录上分别改题面或孩子原答，原件与旧正文留 revisions。"""
        if not isinstance(obj, dict) or set(obj) - {'record_id', 'child', 'expected_created', 'question', 'answer', 'whole_note', 'verdict'}:
            raise WrongReviewError('请求格式不正确')
        ident = obj.get('record_id')
        if type(ident) is not int or ident <= 0:
            raise WrongReviewError('记录编号不正确')
        child = _text(obj, 'child', 100, required=True, name='孩子')
        expected = _text(obj, 'expected_created', 50, required=True, name='记录版本')
        edits = {k: obj[k] for k in ('question', 'answer', 'whole_note', 'verdict') if k in obj}
        if 'verdict' in edits and (len(edits) > 1 or edits['verdict'] not in VERDICTS):
            raise WrongReviewError('核对结果只能是保留待核、仍是错题或识别误差不算错')
        if not edits or ('whole_note' in edits and len(edits) > 1):
            raise WrongReviewError('请只改题面、孩子原答，或整段编辑其一')
        for key, value in edits.items():
            if not isinstance(value, str) or len(value) > 4000 or (key not in ('whole_note', 'verdict') and not value.strip()):
                raise WrongReviewError('更正内容格式不正确')
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM records WHERE id=?', (ident,)).fetchone()
            if row is None or row['source'] != SOURCE or self.app.child_names(c).get(row['child'], row['child']) != child:
                raise WrongReviewError('找不到这个孩子的这条错题，未保存', 404, 'wrong_unknown')
            if row['created'] != expected:
                last = c.execute('SELECT previous,changed FROM revisions WHERE record_id=? ORDER BY id DESC LIMIT 1', (ident,)).fetchone()
                prior = json.loads(last['previous']) if last else None
                current = dict(row)
                # 只认自己的重放：最后一次修订正好从请求的版本产生当前版本，且除正文/版本外的每一列（孩子、日、科目、来源、
                # 原件、关联、提交标识……）都与当时依据相同，按同一合并规则得到的正文也等于当前正文。别人改了任何其他列，
                # 即使正文碰巧一样，也不是同一原依据：409 零写。
                if (prior is not None and prior.get('created') == expected and last['changed'] == row['created']
                        and set(prior) == set(current)
                        and all(prior[k] == current[k] for k in current if k not in ('note', 'created'))):
                    try:
                        merged = apply_edits(prior.get('note') or '', **edits)
                    except WrongReviewError:
                        merged = None
                    if merged == row['note']:
                        return dict(ok=True, record_id=ident, created=row['created'], note=row['note'], replayed=True)
                raise WrongReviewError('这条记录已被改过，本次未保存；草稿仍保留，请重开核对后再改', 409, 'record_changed')
            note = apply_edits(row['note'] or '', **edits)
            # 识别更正须真的改了文字：与原正文相同的题面/原答/整段不写修订、不补“识别已更正/待核”、不清家长核定，
            # 也不回成功（原样再发曾被当成重放，表单随即静默关闭、草稿丢失）。零写，草稿由客户端保留。
            if 'verdict' not in edits and (note == row['note'] or merge_note(row['note'] or '', **edits) == (row['note'] or '')):
                raise WrongReviewError('题面、孩子原答和整段正文都与原记录相同，没有要保存的更正；原记录未改动', 400, 'nothing_changed')
            if len(note) > 4000:
                raise WrongReviewError('更正后正文超过4000字，未保存')
            if note == row['note']:
                return dict(ok=True, record_id=ident, created=row['created'], note=note, replayed=True)
            stamp = self.app.dt.datetime.now()
            try:
                earlier = self.app.dt.datetime.fromisoformat(row['created'])
            except (TypeError, ValueError):
                earlier = None
            if earlier is not None and stamp <= earlier:
                stamp = earlier + self.app.dt.timedelta(microseconds=1)
            now = stamp.isoformat()
            c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (?,?,?)',
                      (ident, json.dumps(dict(row), ensure_ascii=False), now))
            c.execute('UPDATE records SET note=?,created=? WHERE id=?', (note, now, ident))
        return dict(ok=True, record_id=ident, created=now, note=note, replayed=False)

    def save(self, obj):
        """保存家长核对后的错题为学习记录；同一批请求重放幂等。"""
        if not isinstance(obj, dict):
            raise WrongReviewError('请求格式不正确')
        child = _text(obj, 'child', 100, required=True, name='孩子')
        day = _text(obj, 'day', 10, required=True, name='日期')
        if not DAY.fullmatch(day):
            raise WrongReviewError('日期格式不正确')
        subject = _text(obj, 'subject', 80, name='科目')
        batch = _text(obj, 'request_key', 64, required=True, name='提交标识')
        if not BATCH_KEY.fullmatch(batch):
            raise WrongReviewError('提交标识格式不正确')
        items = obj.get('items')
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_SAVE_ITEMS:
            raise WrongReviewError('每次保存1到%d条错题' % MAX_SAVE_ITEMS)
        task_id = _text(obj, 'task_id', 30)
        # 人工录入的最小显式标识（AC13）：只影响无原作业条目的来源说明与“框题零文字”放行；旧 AI 照片核对不带它，原样不变。
        manual = obj.get('manual', False)
        if not isinstance(manual, bool):
            raise WrongReviewError('请求格式不正确')
        manual = manual and not task_id
        feedback_id = obj.get('feedback_record_id')
        feedback_created = _text(obj, 'feedback_created', 50)
        feedback_linked_at = _text(obj, 'feedback_linked_at', 50)
        # 从原作业直接手记（不预造反馈）：只带 task_id、不带任何反馈上下文字段，保存事务内再核同孩原 homework。
        # 带了反馈字段（含 null/空值、半缺或写错）一律走原反馈核对，不能落到这里绕过。
        direct = bool(task_id) and not any(key in obj for key in FEEDBACK_KEYS)
        if not direct and (bool(task_id) != (feedback_id is not None) or (feedback_id is not None and
                (type(feedback_id) is not int or feedback_id <= 0))):
            raise WrongReviewError('请从同一份作业反馈进入错题核对')
        if task_id and not direct and not feedback_created:
            raise WrongReviewError('原作答版本无法核对，请重新打开作业反馈')
        # 独立人工录入不得夹带半截原作答上下文：残留反馈字段说明来自原作业，须回原作业核对，不静默降级。
        if not task_id and any(key in obj for key in FEEDBACK_KEYS):
            raise WrongReviewError('请从同一份作业反馈进入错题核对')

        parsed = []
        with self.app.connect() as c:
            c.row_factory = sqlite3.Row
            names = set(self.app.child_names(c).values())
            if child not in names:
                raise WrongReviewError('请选择孩子')
            for index, item in enumerate(items, 1):
                if not isinstance(item, dict):
                    raise WrongReviewError('第%d条错题格式不正确' % index)
                attachment = item.get('attachment')
                region = item.get('region')
                # 人工录入（AC13）：无原作业、无照片也可保存文字/口述错题或观察，不造占位任务/反馈。
                if attachment in (None, ''):
                    attachment = ''
                    mime = ''
                else:
                    row, _ = self._image_row(c, attachment)
                    attachment = row['id']
                    mime = row['mime']
                audio = item.get('audio')
                audio = '' if audio in (None, '') else self._audio_row(c, audio)['id']
                # 题面/原答取自“读这道题”的草稿：只影响来源说明（不能再写“未经模型”），只给记一笔里本条新附的照片。
                region_read = item.get('region_read', False)
                if not isinstance(region_read, bool) or region_read and not (manual and attachment):
                    raise WrongReviewError('第%d条错题的读图来源只用于记一笔里本条所附的照片' % index)
                if region is not None:
                    # 原作答反馈的已存照片（原规则），或没有原作业的人工照片题只框本条所附原图（AC13）；从原作业直接手记仍不收框。
                    if direct or not attachment:
                        raise WrongReviewError('原图框题只能框本条所附照片或原作业已保存的照片记录')
                    region = _region(region, index)
                label = _text(item, 'label', fwq.LIMITS['label'], name='题号')
                text = _text(item, 'text', fwq.LIMITS['text'], name='题面', multiline=True)
                answer = _text(item, 'answer', fwq.LIMITS['answer'], name='原答案', multiline=True)
                correction = _text(item, 'correction', fwq.LIMITS['correction'], name='订正', multiline=True)
                note_extra = _text(item, 'note', 1000, name='备注', multiline=True)
                topic_hint = _text(item, 'topic_hint', fwq.LIMITS['topic_hint'], name='知识点候选')
                error_hint = _text(item, 'error_hint', fwq.LIMITS['error_hint'], name='错误类型候选')
                unknown = _text(item, 'unknown_reason', 200, name='未判定原因', multiline=True)
                if not (label or text or answer or correction or unknown):
                    if manual and attachment and region is not None:
                        # 家长已附本题原图并框出这一道：零文字也可先存，明确待核（不造题面/题号，不判对错、不计掌握）。
                        unknown = '家长已框出这道题，题面与孩子原答尚未核字'
                    elif manual and attachment:
                        raise WrongReviewError('请在照片上框出这一道题，或说/写一句再保存')
                    else:
                        # 只有观察/备注是普通学习进展，走原学习记录保存，不伪装成错题。
                        raise WrongReviewError('第%d条没有题面、原答、订正或未判定原因；只写观察请保存为学习进展' % index)
                parsed.append(dict(attachment=attachment, label=label, text=text,
                                   answer=answer, correction=correction, note=note_extra,
                                   topic_hint=topic_hint, error_hint=error_hint, region=region, mime=mime,
                                   audio=audio, unknown=unknown, region_read=region_read))

        records = []
        for index, item in enumerate(parsed, 1):
            heading = (subject + '错题' if subject else '错题') + ('：' + item['label'] if item['label'] else '')
            if not item['label']:
                heading += '（第%d处）' % index
            lines = []
            if item['text']:
                lines.append('题面：' + item['text'])
            if item['answer']:
                lines.append('学生原答：' + item['answer'])
            if item['correction']:
                lines.append('可见订正/正确答案：' + item['correction'])
            if item['note']:
                lines.append('家长备注：' + item['note'])
            if item['topic_hint']:
                lines.append('知识点（家长核对）：' + item['topic_hint'])
            if item['error_hint']:
                lines.append('错误类型（家长核对）：' + item['error_hint'])
            if item['unknown']:
                # 模糊/未判定：原因随正文保存重开可见；不登记知识点、不当作答错或掌握依据。
                heading = '【待核】' + heading
                lines.append(UNKNOWN_PREFIX + item['unknown'])
            lines.append(('家长从原作业直接记录，未对照已保存的作答反馈；' if direct else
                          '家长对照原作答记录；' if task_id else
                          '家长人工选图记录（可框题），题面/原答取自读图草稿，家长已核对；' if item['region_read'] else
                          '家长人工选图记录（可框题），未经模型；' if manual and item['attachment'] else
                          '由照片标注生成，家长已核对；' if item['attachment'] else
                          '家长人工记录（无原作业/照片），未经模型；') + '这不是掌握程度结论。')
            record = dict(
                child=child, day=day, category='学习进展', subject=subject,
                title=heading[:200], note='\n'.join(lines), source=SOURCE,
                attachments=[a for a in (item['attachment'], item['audio']) if a], followup_kind='',
                request_key=('%s-%02d' % (batch, index))[:128],
            )
            if feedback_id is not None:
                record['related_record_id'] = feedback_id
                record['linked_task_id'] = task_id
            elif direct:
                # 只挂原作业（save_record 的显式事项关联再核同孩）；没有原作答可关联，不造占位反馈。
                record['linked_task_id'] = task_id
            if item['region'] is not None:
                # 范围进入原提交指纹：同一提交标识改了框即 request_conflict，零写入。
                record['wrong_region'] = dict(item['region'], upload_id=item['attachment'])
            if len(record['note']) > 4000:
                raise WrongReviewError('第%d条错题总内容超过4000字，本批尚未保存；请精简题面、原答、订正或备注后重试，草稿仍保留。' % index)
            records.append(record)

        saved = []
        with self.app.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if direct:
                task = next((t for t in self.app.tasks(c) if t['id'] == task_id), None)
                if task is None or task['child'] != child or task.get('agenda', {}).get('category') != 'homework':
                    raise WrongReviewError('原作业已不存在、不属于这个孩子或不是作业，错题未保存；请从原作业重新记录',
                                           409, 'wrong_task_changed')
            elif task_id:
                task = next((t for t in self.app.tasks(c) if t['id'] == task_id), None)
                feedback = c.execute('SELECT * FROM records WHERE id=?',
                                     (feedback_id,)).fetchone()
                if (task is None or task['child'] != child or task.get('agenda',{}).get('category')!='homework' or feedback is None or
                        self.app.child_names(c).get(feedback['child'], feedback['child']) != child or
                        not self.app.homework_answer_record(feedback,task_id) or
                        self.app.legacy_homework_review_files(c,feedback) or
                        (feedback['source'] != '事项:' + task_id and
                         (not feedback_linked_at or feedback_linked_at != feedback['linked_task_at'])) or
                        feedback['created'] != feedback_created or
                        any(item['attachment'] and item['attachment'] not in json.loads(feedback['attachments']) for item in parsed)):
                    raise WrongReviewError('原作业反馈、孩子或照片已变化，请从原作业重新核对', 409, 'wrong_feedback_changed')
            framed = [item for item in parsed if item['region'] is not None]
            if framed and not task_id:
                # 无原作业框题只给本条人工新附的照片：已属于原作业反馈或另一条记录的照片，必须从原作业进入（原规则），零写拒绝。
                for item, record in zip(parsed, records):
                    if item['region'] is None:
                        continue
                    for other in c.execute("SELECT request_key FROM records WHERE attachments LIKE ?", ('%' + item['attachment'] + '%',)):
                        if other['request_key'] != record['request_key']:
                            raise WrongReviewError('这张照片已属于原作业或另一条记录，框题请从原作业进入', 400, 'wrong_region_foreign_photo')
            if framed:
                if task_id and (feedback['subject'] or '') != subject:
                    raise WrongReviewError('错题科目与原作答不一致，请从原作业重新核对', 409, 'wrong_feedback_changed')
                child_id = next(p['id'] for p in self.app.profiles(c) if p['name'] == child)
                for item in framed:
                    data = (self.app.DATA / 'uploads' / item['attachment']).read_bytes()
                    size = _image_size(data, item['mime'])
                    region = item['region']
                    # 浏览器按方向显示的自然尺寸只能等于原文件尺寸或其90°旋转；其他一律不核准。
                    if size is None or (region['natural_width'], region['natural_height']) not in (size, size[::-1]):
                        raise WrongReviewError('这张照片的尺寸或格式无法与原件核对，框选未保存；请点“清除框”后直接保存这条错题', 409, 'wrong_region_unverified')
                    item['meta'] = dict(child_id=child_id, task_id=task_id or '', feedback_record_id=feedback_id or 0,
                                        feedback_created=feedback_created or '', upload_id=item['attachment'],
                                        upload_sha256=hashlib.sha256(data).hexdigest(),
                                        natural_w=region['natural_width'], natural_h=region['natural_height'],
                                        x=region['x'], y=region['y'], width=region['width'], height=region['height'])
                c.execute(REGION_TABLE)
            _ensure_topics(c)
            for record, item in zip(records, parsed):
                result = self.app.save_record(record, connection=c)
                hint = '' if item.get('unknown') else (item.get('topic_hint') or '')
                if hint and not result.get('replayed'):
                    topic_id, canonical = resolve_topic(hint)
                    c.execute('INSERT OR REPLACE INTO wrong_topics (record_id,topic_id,name,source,created_at) VALUES (?,?,?,?,?)',
                              (result['record_id'], topic_id, canonical or hint, 'model_hint',
                               self.app.dt.datetime.now().isoformat(timespec='seconds')))
                if item['region'] is not None:
                    meta = item['meta']
                    prior = c.execute('SELECT * FROM wrong_regions WHERE record_id=?', (result['record_id'],)).fetchone()
                    if result.get('replayed'):
                        if prior is None or any(prior[k] != meta[k] for k in REGION_FIELDS):
                            raise WrongReviewError('同一提交标识的框选与已保存的不一致，请先核对原提交', 409, 'request_conflict')
                    else:
                        c.execute('INSERT INTO wrong_regions (record_id,%s,created) VALUES (?,%s,?)' % (','.join(REGION_FIELDS), ','.join('?' * len(REGION_FIELDS))),
                                  (result['record_id'], *(meta[k] for k in REGION_FIELDS), self.app.dt.datetime.now().isoformat(timespec='seconds')))
                saved.append(dict(id=result.get('record_id'),
                                  existing=bool(result.get('replayed')), title=record['title']))
        return dict(ok=True, saved=saved, count=len(saved))
