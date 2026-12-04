"""记一笔框出的一道题：家长明确点“读这道题”才读一次，题面/孩子原答/批改分开成可改草稿（AC13）。

全虚构：原图是程序生成的色块小图（JPEG 由本机 sips 从同一程序生成的 PNG 编码，再写入虚构 Exif/XMP）。模型一律是固定假回执：
或替换读题函数，或由本进程在 127.0.0.1 起的假模型端点只记下实际收到的请求字节；不连接任何实际产品模型，不读家庭资料。
发给模型的裁片用本文件里独立于 sips 的最小 PNG 解码逐点核对。可选 FAMILY_REGION_FIXTURES 指向外部虚构样张目录（含 ORACLE.json）。
"""
import base64
import hashlib
import json
import os
import random
import sqlite3
import struct
import sys
import tempfile
import threading
import unittest
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import app
import family_llm
import family_wechat_media
import family_wrong_questions as fwq
import family_wrong_review as fwr
import test_wrong_review as base
from test_wrong_regions import png

HAS_SIPS = sys.platform == 'darwin' and os.access(fwr.SIPS, os.X_OK)
needs_sips = unittest.skipUnless(HAS_SIPS, '需要 macOS 自带 /usr/bin/sips（读这道题在本机裁片）')
PIXEL_ONLY = {'IHDR', 'PLTE', 'tRNS', 'IDAT', 'IEND'}


def exif(orientation, order=b'MM', make=None):
    """只含方向标记（0x0112）的最小 TIFF 块；可另加虚构机型文字（0x010F），用来核对它不会随裁片发出。"""
    end = '>' if order == b'MM' else '<'
    entries, tail = [], b''
    if make is not None:
        tail = make + b'\x00'
        entries.append(struct.pack(end + 'HHII', 0x010F, 2, len(tail), 8 + 2 + 12 * 2 + 4))
    entries.append(struct.pack(end + 'HHI', 0x0112, 3, 1) + struct.pack(end + 'H', orientation) + b'\x00\x00')
    return (order + struct.pack(end + 'HI', 42, 8) + struct.pack(end + 'H', len(entries)) + b''.join(entries)
            + struct.pack(end + 'I', 0) + tail)


def jpeg(width, height, orientation=None):
    """只有文件头、可选 Exif 方向段和尺寸段的虚构 JPEG（不能解码：只供原件核对与“裁不出就不读”）。"""
    app1 = b''
    if orientation is not None:
        body = b'Exif\x00\x00' + exif(orientation, b'II')
        app1 = b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body
    sof = b'\xff\xc0' + struct.pack('>HBHHB', 17, 8, height, width, 3) + b'\x01\x22\x00\x02\x11\x01\x03\x11\x01'
    sos = b'\xff\xda' + struct.pack('>HB', 12, 3) + b'\x01\x00\x02\x11\x03\x11\x00\x3f\x00' + b'\x00' * 8  # 没有量化/哈夫曼表
    return b'\xff\xd8' + app1 + sof + sos + b'\xff\xd9'


def chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)


def png_exif(width, height, orientation, late=False):
    data = png(width, height)
    if late:  # 放在图像数据之后（IEND 之前）：实测 Chromium 与 macOS 都不按它转向
        return data[:-12] + chunk(b'eXIf', exif(orientation)) + data[-12:]
    return data[:33] + chunk(b'eXIf', exif(orientation)) + data[33:]  # 紧跟 IHDR 之后


def png_rgb(width, height, pixel, extra=b''):
    """程序生成的 8 位 RGB PNG：pixel(x, y) 给每点颜色；extra 是紧跟 IHDR 的附加块。"""
    raw = b''.join(b'\x00' + b''.join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) + extra
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def xmp(orientation, note='虚构XMP说明-只留本机', attribute=False):
    claim = '' if orientation is None else (' tiff:Orientation="%s"' % orientation if attribute else '')
    element = '' if orientation is None or attribute else '<tiff:Orientation>%s</tiff:Orientation>' % orientation
    return ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"%s>'
            '%s<dc:description>%s</dc:description></rdf:Description></rdf:RDF></x:xmpmeta>' % (claim, element, note)).encode('utf-8')


def xmp_chunk(orientation, compressed=False, **kw):
    text = xmp(orientation, **kw)
    return chunk(b'iTXt', b'XML:com.adobe.xmp\x00' + (b'\x01\x00' if compressed else b'\x00\x00') + b'\x00\x00'
                 + (zlib.compress(text) if compressed else text))


def decode_png(data):
    """独立于 sips 的最小 PNG 解码（8 位、非隔行；灰、灰α、RGB、RGBA）→ (宽, 高, 每行 RGB, 块类型序列)。"""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    pos, idat, kinds = 8, b'', []
    while pos < len(data):
        size, kind = struct.unpack('>I', data[pos:pos + 4])[0], data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + size]
        kinds.append(kind.decode('ascii'))
        if kind == b'IHDR':
            width, height, depth, color, _, _, interlace = struct.unpack('>IIBBBBB', body)
        elif kind == b'IDAT':
            idat += body
        pos += 12 + size
    assert depth == 8 and interlace == 0 and color in (0, 2, 4, 6), (depth, color, interlace)
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    raw, stride, rows, prev, at = zlib.decompress(idat), width * channels, [], bytearray(width * channels), 0
    for _ in range(height):
        kind, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b, c = prev[i], (prev[i - channels] if i >= channels else 0)
            if kind == 1:
                line[i] = (line[i] + a) & 255
            elif kind == 2:
                line[i] = (line[i] + b) & 255
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif kind == 4:
                p = a + b - c
                line[i] = (line[i] + (a if abs(p - a) <= abs(p - b) and abs(p - a) <= abs(p - c) else b if abs(p - b) <= abs(p - c) else c)) & 255
        rows.append([tuple(line[x * channels:x * channels + 3]) if channels >= 3 else (line[x * channels],) * 3 for x in range(width)])
        prev = line
    return width, height, rows, kinds


# 显示坐标 (u, v) 在文件原像素中的位置（Exif 方向的定义；另用 Chromium 151 与 macOS NSImage 对 8 种方向逐点核对一致）。
STORED = {1: lambda u, v, w, h: (u, v), 2: lambda u, v, w, h: (w - 1 - u, v), 3: lambda u, v, w, h: (w - 1 - u, h - 1 - v),
          4: lambda u, v, w, h: (u, h - 1 - v), 5: lambda u, v, w, h: (v, u), 6: lambda u, v, w, h: (v, h - 1 - u),
          7: lambda u, v, w, h: (w - 1 - v, h - 1 - u), 8: lambda u, v, w, h: (w - 1 - v, u)}


def stored(display, width, height, orientation):
    """按显示画面 display(u, v)（width×height）反推带这个方向标记时文件里存的原像素：(原宽, 原高, pixel(x, y))。"""
    w, h = (width, height) if orientation <= 4 else (height, width)
    grid = [[None] * w for _ in range(h)]
    for v in range(height):
        for u in range(width):
            x, y = STORED[orientation](u, v, w, h)
            grid[y][x] = display(u, v)
    return w, h, lambda x, y: grid[y][x]


def sips_jpeg(png_bytes):
    """本机 sips 把程序生成的 PNG 编成 JPEG（只在测试里造原件）；再去掉它自带的 APP1，换成指定的虚构 Exif/XMP。"""
    with tempfile.TemporaryDirectory(prefix='synthetic-region-jpeg-') as tmp:
        source, target = Path(tmp) / 'raw.png', Path(tmp) / 'raw.jpg'
        source.write_bytes(png_bytes)
        family_wechat_media.bounded_process([fwr.SIPS, '-s', 'format', 'jpeg', '-s', 'formatOptions', '95', str(source), '--out', str(target)],
                                            {'PATH': '/usr/bin:/bin'}, 30, 4096)
        return target.read_bytes()


def with_app1(data, *bodies):
    """JPEG：保留 APP0，去掉原有 APP1，在其后插入给定的 APP1（Exif/XMP）段；图像数据原样。"""
    pos, segments = 2, []
    while data[pos + 1] != 0xDA:
        length = struct.unpack('>H', data[pos + 2:pos + 4])[0]
        segments.append(data[pos:pos + 2 + length])
        pos += 2 + length
    app1 = [b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body for body in bodies]
    return (data[:2] + b''.join([s for s in segments if s[1] == 0xE0] + app1 + [s for s in segments if s[1] not in (0xE0, 0xE1)])
            + data[pos:])


EXIF_APP1 = lambda orientation, make=b'FictionalCam': b'Exif\x00\x00' + exif(orientation, b'II', make)
XMP_APP1 = lambda orientation, **kw: b'http://ns.adobe.com/xap/1.0/\x00' + xmp(orientation, **kw)

# 与外部虚构样张同一版面（横向 480×320 显示）：右侧绿色题块里有不对称的“＋/－”记号（白横画、极淡竖画），框外左上红块、下方紫块。
WHITE, GREEN, RED, PURPLE, FAINT = (255, 255, 255), (20, 158, 69), (224, 18, 31), (122, 33, 189), (145, 199, 158)
PHONE_BOX = (281, 90, 176, 130)
PHONE_REGION = dict(x=281 / 480, y=90 / 320, width=176 / 480, height=130 / 320, natural_width=480, natural_height=320)


def phone(u, v):
    if u == 327 and 129 <= v <= 139:
        return FAINT
    if 316 <= u <= 338 and 133 <= v <= 134:
        return WHITE
    if 286 <= u <= 449 and 94 <= v <= 215:
        return GREEN
    if 30 <= u <= 77 and 32 <= v <= 89:
        return RED
    if 190 <= u <= 230 and 230 <= v <= 280:
        return PURPLE
    return WHITE


def ramp(u, v):
    """每个显示位置颜色都不同（96×64）：任何转向、镜像或错位都对不上。"""
    return (u * 2, v * 3, (u + 2 * v) % 256)


PALETTE = [(r, g, b) for r in (30, 130, 230) for g in (30, 130, 230) for b in (30, 130, 230)][:24]


def blocks(u, v):
    """96×64 显示画面上 6×4 个 16 像素色块，供有损 JPEG 按块心核对。"""
    return PALETTE[(v // 16) * 6 + u // 16]


GRID_REGION = dict(x=20 / 96, y=4 / 64, width=56 / 96, height=40 / 64, natural_width=96, natural_height=64)  # 显示 (20,4) 起 56×40


def nearest(pixel, palette):
    return min(palette, key=lambda c: sum((a - b) ** 2 for a, b in zip(pixel, c)))


def receipt(question='', answer='', marks='', q_unclear='', a_unclear=''):
    return dict(question=dict(text=question, unclear=q_unclear), answer=dict(text=answer, unclear=a_unclear), marks=marks)


class Capture:
    def __init__(self, result):
        self.result, self.calls = result, []

    def __call__(self, messages, schema, name, timeout=60, *, data_path=None):
        self.calls.append(dict(messages=messages, schema=schema, name=name, timeout=timeout))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class RegionReadModelTest(unittest.TestCase):
    """读图草稿的结构：一次既有产品模型请求（这里是假回执），只带本机裁好的这一框，三处分开，不判对错。"""
    crop = dict(data=png(176, 130), mime='image/png')

    def call(self, result, image=None):
        capture = Capture(result)
        with patch.object(family_llm, 'configuration', return_value=('http://example.invalid/v1/chat/completions', 'synthetic')), \
                patch.object(family_llm, '_chat_json', capture):
            out = fwq.read_region(image or self.crop)
        return out, capture

    def test_reads_printed_question_child_answer_and_marks_apart_in_one_call(self):
        out, capture = self.call(receipt('5＋2', '3', '算式旁有红叉'))
        self.assertEqual(out, receipt('5＋2', '3', '算式旁有红叉'))
        self.assertEqual(len(capture.calls), 1)
        call = capture.calls[0]
        self.assertEqual(call['name'], 'family_wrong_region_read')
        self.assertEqual(call['schema']['required'], ['question', 'answer', 'marks'])
        system = call['messages'][0]['content']
        for phrase in ('印刷', '孩子自己写', '批改', '不要判断对错', '□', '转正并裁好', '框外的内容没有发送'):
            self.assertIn(phrase, system)
        for gone in ('1000', '坐标', 'box'):  # 只发裁片：不再用整图坐标指位置
            self.assertNotIn(gone, system)
        parts = call['messages'][1]['content']
        self.assertEqual([p['type'] for p in parts], ['text', 'image_url'])
        self.assertEqual(parts[1]['image_url']['url'], 'data:image/png;base64,' + base64.b64encode(self.crop['data']).decode('ascii'))
        self.assertFalse(any(word in parts[0]['text'] for word in ('box', '{', '坐标')))

    def test_a_placeholder_for_an_unclear_symbol_is_always_flagged(self):
        out, _ = self.call(receipt('5□2', '3'))
        self.assertEqual(out['question']['text'], '5□2')
        self.assertTrue(out['question']['unclear'])
        self.assertEqual(out['answer'], dict(text='3', unclear=''))

    def test_malformed_receipt_or_image_never_becomes_a_draft(self):
        for bad in (dict(receipt('5＋2', '3'), correct='7'), dict(question=dict(text='5＋2'), answer=dict(text='3', unclear=''), marks=''),
                    receipt('5＋2\x00', '3')):
            with self.assertRaises(family_llm.LLMDraftError):
                self.call(bad)
        capture = Capture(receipt('1', '2'))
        with patch.object(family_llm, 'configuration', return_value=('http://example.invalid/v1/chat/completions', 'synthetic')), \
                patch.object(family_llm, '_chat_json', capture):
            # 只收本机裁好的 PNG：原 JPEG、空图、超限或未声明类型都不发
            for image in (dict(data=jpeg(300, 200), mime='image/jpeg'), dict(data=b'', mime='image/png'), dict(data=png(10, 10)),
                          dict(data=b'x' * (family_llm.MAX_INPUT + 1), mime='image/png'), None):
                with self.assertRaises(ValueError):
                    fwq.read_region(image)
            with self.assertRaises(ValueError):
                fwq.read_region(self.crop, timeout=0)
        self.assertEqual(capture.calls, [])

    @needs_sips
    def test_an_oversized_crop_uses_the_existing_jpeg_preview_without_original_metadata(self):
        """超过 8MiB 的 RGB 裁片沿用既有同尺寸 JPEG 预览：从无元数据的裁片生成，不带方向或原照片信息。"""
        noise = random.Random(7)
        grain = [[(noise.randrange(256), noise.randrange(256), noise.randrange(256)) for _ in range(160)] for _ in range(120)]
        crop = dict(data=png_rgb(160, 120, lambda x, y: grain[y][x]), mime='image/png')
        with patch.object(family_llm, 'MAX_MODEL_PNG', len(crop['data']) - 1):  # 裁片比上限多1字节
            out, capture = self.call(receipt('5－2', '3'), crop)
        url = capture.calls[0]['messages'][1]['content'][1]['image_url']['url']
        self.assertTrue(url.startswith('data:image/jpeg;base64,'))
        sent = base64.b64decode(url.split(',', 1)[1])
        self.assertEqual(fwr._orientation_claims(sent, 'image/jpeg'), ())
        self.assertIn(fwr._exif_orientation(sent, 'image/jpeg'), (1,))
        self.assertEqual(fwr._image_size(sent, 'image/jpeg'), (160, 120))
        self.assertEqual(out['question']['text'], '5－2')


class RegionMetadataTest(unittest.TestCase):
    """方向标记的来源与解码副本：只读结构、不解码像素。"""

    def test_xmp_orientation_claims_are_read_from_png_and_jpeg(self):
        plain = png(20, 10)
        cases = ((plain, ()), (png_exif(20, 10, 6), ()),
                 (plain[:33] + xmp_chunk(6) + plain[33:], (6,)),
                 (plain[:33] + xmp_chunk(3, compressed=True) + plain[33:], (3,)),
                 (plain[:33] + xmp_chunk(8, attribute=True) + plain[33:], (8,)),
                 (plain[:33] + xmp_chunk(None) + plain[33:], ()),
                 (plain[:33] + chunk(b'tEXt', b'Comment\x00tiff:Orientation>x<') + plain[33:], None),
                 (plain[:33] + chunk(b'zTXt', b'XML:com.adobe.xmp\x00\x00' + zlib.compress(b' ' * (fwr.MAX_TEXT_CHUNK + 10))) + plain[33:], None),
                 (plain[:40], None))
        for data, claims in cases:
            self.assertEqual(fwr._orientation_claims(data, 'image/png'), claims)
        stub = jpeg(30, 20, orientation=6)
        withxmp = stub[:2] + b'\xff\xe1' + struct.pack('>H', len(XMP_APP1(6)) + 2) + XMP_APP1(6) + stub[2:]
        self.assertEqual(fwr._orientation_claims(stub, 'image/jpeg'), ())
        self.assertEqual(fwr._orientation_claims(withxmp, 'image/jpeg'), (6,))
        self.assertEqual(fwr._exif_orientation(withxmp, 'image/jpeg'), 6)
        self.assertIsNone(fwr._orientation_claims(b'RIFF\x24\x00\x00\x00WEBPVP8 ', 'image/webp'))

    def test_an_exif_chunk_after_the_image_data_is_not_trusted_to_turn_the_photo(self):
        self.assertEqual(fwr._exif_orientation(png_exif(20, 10, 3), 'image/png'), 3)
        self.assertIsNone(fwr._exif_orientation(png_exif(20, 10, 3, late=True), 'image/png'))
        self.assertEqual(fwr._exif_orientation(png_exif(20, 10, 1, late=True), 'image/png'), 1)

    def test_the_decode_copy_drops_only_orientation_bearing_metadata(self):
        plain = png(20, 10)
        tagged = plain[:33] + chunk(b'sRGB', b'\x00') + chunk(b'eXIf', exif(6)) + xmp_chunk(6) + chunk(b'tEXt', b'Comment\x00x') + plain[33:]
        copy = fwr._decode_copy(tagged, 'image/png')
        self.assertEqual(copy, plain[:33] + chunk(b'sRGB', b'\x00') + plain[33:])
        self.assertEqual(fwr._orientation_claims(copy, 'image/png'), ())
        self.assertEqual(fwr._exif_orientation(copy, 'image/png'), 1)
        stub = jpeg(30, 20, orientation=6)
        withxmp = stub[:2] + b'\xff\xe1' + struct.pack('>H', len(XMP_APP1(6)) + 2) + XMP_APP1(6) + stub[2:]
        self.assertEqual(fwr._decode_copy(withxmp, 'image/jpeg'), jpeg(30, 20))
        for broken, mime in ((plain[:40], 'image/png'), (b'\xff\xd8\x00', 'image/jpeg'), (b'RIFF', 'image/webp')):
            self.assertIsNone(fwr._decode_copy(broken, mime))


class RegionReadHTTPTest(unittest.TestCase):
    setUp = base.WrongReviewHTTPTest.setUp
    tearDown = base.WrongReviewHTTPTest.tearDown
    request = base.WrongReviewHTTPTest.request
    upload = base.WrongReviewHTTPTest.upload

    def reader(self, result):
        """替换读题函数（模型调用一侧）：记下实际交给它的图——应是本机裁片，不是原图。"""
        calls = []

        def fake(image, timeout=90, *, data_path=None):
            width, height, rows, kinds = decode_png(image['data'])
            calls.append(dict(sha=hashlib.sha256(image['data']).hexdigest(), mime=image['mime'], size=(width, height),
                              chunks=set(kinds), rows=rows))
            if isinstance(result, Exception):
                raise result
            return result
        return calls, patch.object(fwq, 'read_region', side_effect=fake)

    def counts(self):
        with sqlite3.connect(app.DB) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return (c.execute('SELECT count(*) FROM records').fetchone()[0], c.execute('SELECT count(*) FROM uploads').fetchone()[0],
                    'wrong_regions' in tables)

    def wrong(self, ident):
        return next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)

    def entry(self, ident, name='示例甲'):
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == name)
        status, out = self.request('/api/day?child_id=%s&day=2026-12-04' % child['id'])
        self.assertEqual(status, 200, out)
        return next(e for s in out['learning']['subjects'] for e in s['evidence'] if e['record_id'] == ident)

    @staticmethod
    def region(w, h, **change):
        return dict(dict(x=0.1, y=0.2, width=0.5, height=0.4, natural_width=w, natural_height=h), **change)

    def save(self, photo, region, key=None, **item):
        body = dict(child='示例甲', day='2026-12-04', subject='数学', request_key=key or uuid.uuid4().hex, manual=True,
                    items=[dict(dict(attachment=photo, region=region, region_read=True), **item)])
        return self.request('/api/wrong/save', body)

    @needs_sips
    def test_misread_minus_is_corrected_in_the_question_only(self):
        """原图 5−2、孩子写 3；假回执读成 5＋2/3。只改题面，原答 3、原图和范围原样；读取本身零写入，只交出这一框。"""
        image = png(200, 100)
        photo = self.upload('虚构题图.png', image)
        before = self.counts()
        calls, fake = self.reader(receipt('5＋2', '3', '算式旁有红叉'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 200, out)
        self.assertEqual((out['question'], out['answer'], out['marks']), (dict(text='5＋2', unclear=''), dict(text='3', unclear=''), '算式旁有红叉'))
        self.assertEqual((out['attachment'], out['region']), (photo, self.region(200, 100)))
        # 交给模型一侧的是 (20,20) 起 100×40 的裁片（只含像素块），不是原图字节
        self.assertEqual([(c['mime'], c['size'], c['chunks'] <= PIXEL_ONLY) for c in calls], [('image/png', (100, 40), True)])
        self.assertNotEqual(calls[0]['sha'], hashlib.sha256(image).hexdigest())
        self.assertEqual(self.counts(), before)  # 读取不建记录、不另存原件或裁片、不建框表
        key = uuid.uuid4().hex
        status, saved = self.save(photo, self.region(200, 100), key, text='5－2', answer=out['answer']['text'])
        self.assertEqual(status, 200, saved)
        ident = saved['saved'][0]['id']
        rec = self.wrong(ident)
        lines = rec['note'].split('\n')
        self.assertIn('题面：5－2', lines)
        self.assertIn('学生原答：3', lines)
        self.assertNotIn('红叉', rec['note'])  # 批改痕迹不混进题面或原答
        self.assertTrue(any(l.startswith('家长人工选图记录') and '读图草稿' in l for l in lines), rec['note'])
        self.assertNotIn('未经模型', rec['note'])
        self.assertEqual(rec['attachments'], [photo])
        self.assertEqual(rec['wrong_region'], dict(self.region(200, 100), upload_id=photo, feedback_record_id=0, task_id='', current=True))
        self.assertEqual((app.DATA / 'uploads' / photo).read_bytes(), image)
        self.assertEqual(self.entry(ident)['state'], '待订正')
        status, again = self.save(photo, self.region(200, 100), key, text='5－2', answer='3')
        self.assertEqual((status, again['saved'][0]['id'], again['saved'][0]['existing']), (200, ident, True))
        self.assertEqual(len(calls), 1)

    @needs_sips
    def test_answer_only_misread_keeps_the_printed_question(self):
        image = with_app1(sips_jpeg(png_rgb(300, 200, lambda x, y: (200, 200, 200))), EXIF_APP1(1))
        photo = self.upload('虚构题图.jpg', image)  # 带 Exif 但方向不旋转：与显示方向相同，可以读
        calls, fake = self.reader(receipt('5－2', '8'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(300, 200)))
        self.assertEqual(status, 200, out)
        status, saved = self.save(photo, self.region(300, 200), text=out['question']['text'], answer='3')
        self.assertEqual(status, 200, saved)
        lines = self.wrong(saved['saved'][0]['id'])['note'].split('\n')
        self.assertIn('题面：5－2', lines)
        self.assertIn('学生原答：3', lines)
        self.assertEqual((calls[0]['mime'], calls[0]['size']), ('image/png', (150, 80)))  # 原 JPEG 在本机裁成 PNG

    @needs_sips
    def test_ambiguous_symbol_is_saved_as_pending_with_its_reason(self):
        photo = self.upload('虚构题图.png', png(200, 100))
        calls, fake = self.reader(receipt('5□2', '3', q_unclear='运算符被笔画盖住，看不清是＋还是－'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 200, out)
        reason = '题面：' + out['question']['unclear']
        status, saved = self.save(photo, self.region(200, 100), text=out['question']['text'], answer='3', unknown_reason=reason)
        self.assertEqual(status, 200, saved)
        entry = self.entry(saved['saved'][0]['id'])
        self.assertEqual(entry['state'], '待核')
        self.assertIn('运算符被笔画盖住', entry['next'])

    def test_identity_format_and_direction_guards_refuse_before_any_model_call(self):
        ok = self.upload('虚构题图.png', png(200, 100))
        sideways = self.upload('虚构横拍.jpg', jpeg(300, 200, orientation=6))  # 只有文件头：裁不出
        bad_tag = self.upload('虚构坏标记.jpg', jpeg(300, 200, orientation=9))
        xmp_only = self.upload('虚构XMP倒置.png', png(200, 100)[:33] + xmp_chunk(3) + png(200, 100)[33:])
        xmp_conflict = self.upload('虚构方向矛盾.png', png_exif(200, 100, 6)[:33] + xmp_chunk(1) + png_exif(200, 100, 6)[33:])
        late_tag = self.upload('虚构末尾方向.png', png_exif(200, 100, 3, late=True))
        webp = self.upload('虚构.webp', b'RIFF\x24\x00\x00\x00WEBPVP8 ' + b'\x00' * 24)
        audio = self.upload('虚构口述.wav', b'RIFF\x24\x00\x00\x00WAVEfmt ' + b'\x10\x00\x00\x00\x01\x00\x01\x00@\x1f\x00\x00\x80>\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00')
        other = self.upload('虚构另一孩.png', png(200, 100))
        app.save_record(dict(child='示例乙', day='2026-12-03', category='学习进展', title='虚构乙作答', attachments=[other]))
        calls, fake = self.reader(receipt('1', '2'))
        good = dict(child='示例甲', attachment=ok, region=self.region(200, 100))
        with fake:
            for body, code in ((dict(good, child='示例丙'), 400),
                               (dict(good, subject_hint='数学'), 400),
                               (dict(good, region=None), 400),
                               (dict(good, region=self.region(200, 100, width=0.95)), 400),
                               (dict(good, attachment=audio), 400),
                               (dict(good, attachment=webp, region=self.region(200, 100)), 409),
                               (dict(good, region=self.region(100, 200)), 409),
                               # 带 90° 方向标记：框所记的是原文件宽高而不是显示宽高 → 不知道框的是哪一面
                               (dict(good, attachment=sideways, region=self.region(300, 200)), 409),
                               # 显示宽高对上了，但原件解不出：裁不出就不读，也不改发整张原图
                               (dict(good, attachment=sideways, region=self.region(200, 300)), 409),
                               (dict(good, attachment=bad_tag, region=self.region(300, 200)), 409),
                               # XMP 方向：Mac 系统解码会照转、Chromium 不转；与 Exif 不一致就无法确定家长看到的方向
                               (dict(good, attachment=xmp_only), 409),
                               (dict(good, attachment=xmp_conflict, region=self.region(100, 200)), 409),
                               (dict(good, attachment=late_tag), 409),
                               (dict(good, attachment=other), 409)):
                status, out = self.request('/api/wrong/read', body)
                self.assertEqual(status, code, (body, out))
                self.assertTrue(out.get('error'), out)
        self.assertEqual(calls, [])

    def test_a_header_declaring_huge_pixels_is_refused_before_decoding(self):
        bomb = self.upload('虚构巨幅头.jpg', jpeg(60000, 60000))  # 文件很小，头里声明 36 亿像素
        calls, fake = self.reader(receipt('1', '2'))
        decoded = []
        with fake, patch.object(family_wechat_media, 'bounded_process', side_effect=lambda *a, **k: decoded.append(a)):
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=bomb, region=self.region(60000, 60000)))
        self.assertEqual((status, out.get('code')), (409, 'wrong_read_crop_failed'), out)
        self.assertEqual((calls, decoded), ([], []))

    def test_model_failure_is_reported_once_and_writes_nothing(self):
        if not HAS_SIPS:
            self.skipTest('需要 /usr/bin/sips')
        photo = self.upload('虚构题图.png', png(200, 100))
        before = self.counts()
        calls, fake = self.reader(family_llm.LLMDraftError('模型服务连接失败或超时；原件未改动，请重试或手动记录'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 503, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.counts(), before)

    def test_read_draft_provenance_needs_this_manual_photo(self):
        photo = self.upload('虚构题图.png', png(200, 100))
        for item in (dict(text='5－2', region_read=True), dict(attachment=photo, text='5－2', region_read='yes')):
            status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-04', subject='', manual=True,
                                                               request_key=uuid.uuid4().hex, items=[item]))
            self.assertEqual(status, 400, out)
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-04', subject='', manual=True,
                                                           request_key=uuid.uuid4().hex, items=[dict(attachment=photo, text='5－2')]))
        self.assertEqual(status, 200, out)
        self.assertIn('未经模型', self.wrong(out['saved'][0]['id'])['note'])  # 不读就保存：独立手填原样


@needs_sips
class RegionOrientationTest(unittest.TestCase):
    """8 种方向标记：按显示画面框的同一题，本机转正后裁出，交给模型一侧的正是显示画面里的那一块。"""
    setUp = base.WrongReviewHTTPTest.setUp
    tearDown = base.WrongReviewHTTPTest.tearDown
    request = base.WrongReviewHTTPTest.request
    upload = base.WrongReviewHTTPTest.upload
    reader = RegionReadHTTPTest.reader

    def read(self, data, name, region, calls_before, calls):
        photo = self.upload(name, data)
        status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=region))
        self.assertEqual((app.DATA / 'uploads' / photo).read_bytes(), data)  # 原件字节不变
        return status, out, calls[calls_before:]

    def test_png_crops_match_the_displayed_pixels_exactly_in_all_eight_orientations(self):
        calls, fake = self.reader(receipt('7－4', '3'))
        expected = [[ramp(u, v) for u in range(20, 76)] for v in range(4, 44)]
        with fake:
            for orientation in range(1, 9):
                with self.subTest(orientation=orientation):
                    w, h, pixel = stored(ramp, 96, 64, orientation)
                    data = png_rgb(w, h, pixel, chunk(b'eXIf', exif(orientation)))
                    status, out, got = self.read(data, '虚构方向%d.png' % orientation, GRID_REGION, len(calls), calls)
                    self.assertEqual(status, 200, out)
                    self.assertEqual(out['region'], GRID_REGION)
                    self.assertEqual(len(got), 1)
                    self.assertEqual(got[0]['size'], (56, 40))
                    self.assertLessEqual(got[0]['chunks'], PIXEL_ONLY)
                    self.assertEqual(got[0]['rows'], expected)
                    if orientation >= 5:  # 记的是原文件宽高（显示时已转了90°）：不读
                        status, out, got = self.read(data, '虚构方向%d原宽高.png' % orientation,
                                                     dict(GRID_REGION, natural_width=64, natural_height=96), len(calls), calls)
                        self.assertEqual((status, out.get('code'), got), (409, 'wrong_read_unverified', []))

    def test_jpeg_crops_match_the_displayed_blocks_in_all_eight_orientations(self):
        calls, fake = self.reader(receipt('7－4', '3'))
        with fake:
            for orientation in range(1, 9):
                with self.subTest(orientation=orientation):
                    w, h, pixel = stored(blocks, 96, 64, orientation)
                    data = with_app1(sips_jpeg(png_rgb(w, h, pixel)), EXIF_APP1(orientation), XMP_APP1(orientation))
                    status, out, got = self.read(data, '虚构方向%d.jpg' % orientation, GRID_REGION, len(calls), calls)
                    self.assertEqual(status, 200, out)
                    self.assertEqual((got[0]['size'], got[0]['chunks'] <= PIXEL_ONLY), ((56, 40), True))
                    for v in (8, 24, 40):  # 各色块中心（离块边8像素）
                        for u in (24, 40, 56, 72):
                            self.assertEqual(nearest(got[0]['rows'][v - 4][u - 20], PALETTE), blocks(u, v), (orientation, u, v))


class ModelEndpoint:
    """本机假模型端点（127.0.0.1）：只记下实际收到的请求字节，回固定读题回执；不连接任何真实服务。"""

    def __init__(self, answer):
        posts = self.posts = []
        reply = json.dumps({'id': 'synthetic', 'model': 'synthetic-region-model', 'usage': {'prompt_tokens': 3, 'completion_tokens': 2, 'total_tokens': 5},
                            'choices': [{'index': 0, 'finish_reason': 'stop',
                                         'message': {'role': 'assistant', 'content': json.dumps(answer, ensure_ascii=False)}}]}).encode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                posts.append(dict(path=self.path, body=self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def environment(self, data):
        return {'FAMILY_LLM_BASE_URL': 'http://127.0.0.1:%d/v1' % self.server.server_address[1],
                'FAMILY_LLM_MODEL': 'synthetic-region-model', 'FAMILY_DATA': str(data)}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class RegionReadWireTest(unittest.TestCase):
    """经实际 Handler、实际裁片和既有模型传输，取假端点收到的序列化请求，逐点核对发出的图。"""
    setUp = base.WrongReviewHTTPTest.setUp
    tearDown = base.WrongReviewHTTPTest.tearDown
    request = base.WrongReviewHTTPTest.request
    upload = base.WrongReviewHTTPTest.upload
    counts = RegionReadHTTPTest.counts
    answer = receipt('5□2', '3', '算式旁有红叉', q_unclear='运算符的竖画很淡，看不清是＋还是－')

    def read(self, photo, region):
        endpoint = ModelEndpoint(self.answer)
        self.addCleanup(endpoint.close)
        leftovers = sorted(Path(tempfile.gettempdir()).glob('family-wrong-read-*'))
        with patch.dict(os.environ, endpoint.environment(app.DATA)):
            for key in ('FAMILY_LLM_API_KEY', 'FAMILY_LLM_LIGHT_MODEL', 'FAMILY_LLM_REASONING_EFFORT', 'FAMILY_LLM_LIGHT_REASONING_EFFORT'):
                os.environ.pop(key, None)
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=region))
        self.assertEqual(sorted(Path(tempfile.gettempdir()).glob('family-wrong-read-*')), leftovers)  # 临时裁片目录已删
        return status, out, endpoint.posts

    def ledger(self):
        with sqlite3.connect(app.DB) as c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name='llm_usage_ledger'").fetchone():
                return []
            return c.execute('SELECT task, model, state FROM llm_usage_ledger').fetchall()

    def sent(self, post, original, *private):
        """解析假端点收到的实际请求：一张图、无坐标、无原图字节或原照片元数据；返回解出的图（宽, 高, 行, 块）。"""
        body = json.loads(post['body'])
        self.assertEqual(post['path'], '/v1/chat/completions')
        self.assertEqual(body['model'], 'synthetic-region-model')
        self.assertEqual(body['response_format']['json_schema']['name'], 'family_wrong_region_read')
        system, user = body['messages']
        self.assertEqual((system['role'], user['role']), ('system', 'user'))
        self.assertIn('转正并裁好', system['content'])
        images = [p for p in user['content'] if p['type'] == 'image_url']
        texts = [p['text'] for p in user['content'] if p['type'] == 'text']
        self.assertEqual(len(images), 1)
        self.assertFalse(any('box' in t or '坐标' in t or '{' in t for t in texts), texts)
        url = images[0]['image_url']['url']
        self.assertTrue(url.startswith('data:image/png;base64,'), url[:40])
        crop = base64.b64decode(url.split(',', 1)[1])
        self.assertNotIn(base64.b64encode(original).decode('ascii')[:64], post['body'].decode('utf-8'))
        for word in private:
            self.assertNotIn(word, crop)
            self.assertNotIn(word, post['body'])
        self.assertEqual(fwr._exif_orientation(crop, 'image/png'), 1)
        self.assertEqual(fwr._orientation_claims(crop, 'image/png'), ())
        return decode_png(crop)

    def assert_phone_crop(self, decoded, exact):
        width, height, rows, kinds = decoded
        self.assertEqual((width, height), PHONE_BOX[2:])
        self.assertLessEqual(set(kinds), PIXEL_ONLY, kinds)  # 没有 eXIf、XMP 文字块、色彩或尺寸说明
        self.assertEqual(nearest(rows[91][86], (WHITE, GREEN, RED, PURPLE)), GREEN)
        if exact:
            self.assertEqual(rows, [[phone(281 + x, 90 + y) for x in range(176)] for y in range(130)])
            return
        flat = [p for row in rows for p in row]
        self.assertEqual([p for p in flat if nearest(p, (WHITE, GREEN, RED, PURPLE)) in (RED, PURPLE)], [])
        greens = [(x, y) for y, row in enumerate(rows) for x, p in enumerate(row) if nearest(p, (WHITE, GREEN)) == GREEN]
        box = (min(x for x, _ in greens), min(y for _, y in greens), max(x for x, _ in greens), max(y for _, y in greens))
        for got, want in zip(box, (5, 4, 168, 125)):  # 绿色题块在框内的位置（有损编码允许2像素）
            self.assertLessEqual(abs(got - want), 2, box)
        # 不对称的“＋/－”横画在框内左上方 (35..57, 43..44)：任何转向或镜像都会把它移到别处
        bright = [(x, y) for y, row in enumerate(rows) for x, p in enumerate(row) if 8 <= x <= 165 and 7 <= y <= 122 and min(p) > 200]
        mark = (min(x for x, _ in bright), min(y for _, y in bright), max(x for x, _ in bright), max(y for _, y in bright))
        for got, want in zip(mark, (35, 43, 57, 44)):
            self.assertLessEqual(abs(got - want), 2, mark)

    def zero_writes(self, before, photo, original):
        self.assertEqual(self.counts(), before)
        self.assertEqual((app.DATA / 'uploads' / photo).read_bytes(), original)

    @needs_sips
    def test_upright_png_sends_only_the_framed_pixels_once(self):
        original = png_rgb(480, 320, phone, chunk(b'sRGB', b'\x00') + chunk(b'eXIf', exif(1, make=b'FictionalCam')) + xmp_chunk(None))
        photo = self.upload('虚构手机横拍.png', original)
        before = self.counts()
        status, out, posts = self.read(photo, PHONE_REGION)
        self.assertEqual(status, 200, out)
        self.assertEqual((out['attachment'], out['region']), (photo, PHONE_REGION))
        self.assertEqual((out['question'], out['answer'], out['marks']),
                         (dict(text='5□2', unclear='运算符的竖画很淡，看不清是＋还是－'), dict(text='3', unclear=''), '算式旁有红叉'))
        self.assertEqual(len(posts), 1)
        self.assert_phone_crop(self.sent(posts[0], original, b'FictionalCam', '虚构XMP说明'.encode()), exact=True)
        self.zero_writes(before, photo, original)
        self.assertEqual(self.ledger(), [('family_wrong_region_read', 'synthetic-region-model', 'returned')])

    @needs_sips
    def test_rotated_jpeg_is_turned_upright_locally_and_sends_the_same_box(self):
        """文件里竖置 320×480、Exif 6、按屏幕显示横向 480×320：同一显示框读到同一题，不再 409。"""
        w, h, pixel = stored(phone, 480, 320, 6)
        self.assertEqual((w, h), (320, 480))
        original = with_app1(sips_jpeg(png_rgb(w, h, pixel)), EXIF_APP1(6), XMP_APP1(6))
        self.assertEqual((fwr._image_size(original, 'image/jpeg'), fwr._exif_orientation(original, 'image/jpeg')), ((320, 480), 6))
        photo = self.upload('虚构手机竖存.jpg', original)
        before = self.counts()
        status, out, posts = self.read(photo, PHONE_REGION)
        self.assertEqual(status, 200, out)
        self.assertEqual(out['region'], PHONE_REGION)
        self.assertEqual(len(posts), 1)
        self.assert_phone_crop(self.sent(posts[0], original, b'FictionalCam', '虚构XMP说明'.encode()), exact=False)
        self.zero_writes(before, photo, original)
        # 同一张图按原文件宽高记的框：无法确定方向，不读、不发
        status, out, posts = self.read(photo, dict(PHONE_REGION, natural_width=320, natural_height=480))
        self.assertEqual((status, out.get('code'), posts), (409, 'wrong_read_unverified', []))
        self.zero_writes(before, photo, original)
        self.assertEqual(len(self.ledger()), 1)

    @needs_sips
    def test_a_failed_local_crop_sends_nothing_and_never_the_whole_photo(self):
        original = png_rgb(480, 320, phone)
        photo = self.upload('虚构手机横拍.png', original)
        before = self.counts()
        timeout = family_wechat_media.MediaError('process_timeout')
        for label, change in (('没有 sips', patch.object(fwr, 'SIPS', '/nonexistent/sips')),
                              ('裁片超时', patch.object(family_wechat_media, 'bounded_process', side_effect=timeout)),
                              ('转正后尺寸不对', patch.dict(fwr.ORIENT_STEPS, {1: (('-Z', '64'),)})),
                              ('合计时限已到', patch.object(fwr, 'CROP_SECONDS', 0))):
            with self.subTest(label), change:
                status, out, posts = self.read(photo, PHONE_REGION)
                self.assertEqual((status, out.get('code'), posts), (409, 'wrong_read_crop_failed', []), out)
                self.assertIn('不会发出', out['error'])
        self.zero_writes(before, photo, original)
        self.assertEqual(self.ledger(), [])

    def test_metadata_written_by_the_converter_never_reaches_the_model(self):
        """即使转换工具把方向、XMP、色彩配置或文字写进输出，交出的裁片也只剩像素块。"""
        leaky = lambda w, h: png_rgb(w, h, lambda x, y: (x, y, 7), chunk(b'eXIf', exif(6)) + xmp_chunk(6) + chunk(b'pHYs', b'\x00' * 9)
                                     + chunk(b'iCCP', b'fictional\x00\x00' + zlib.compress(b'profile')) + chunk(b'tEXt', b'Comment\x00FictionalCam'))
        steps = []

        def converter(args, env, timeout, max_stdout):
            steps.append(tuple(args[1:-3]))
            out = Path(args[-1])
            out.write_bytes(leaky(56, 40) if '-c' in args else leaky(96, 64))
            return b''
        with patch.object(family_wechat_media, 'bounded_process', side_effect=converter):
            crop = fwr._region_crop(png_rgb(96, 64, ramp), 'image/png', 1, (96, 64), GRID_REGION)
        self.assertEqual(steps, [('-s', 'format', 'png'), ('-c', '40', '56', '--cropOffset', '4', '20')])
        width, height, rows, kinds = decode_png(crop['data'])
        self.assertEqual((crop['mime'], width, height, kinds), ('image/png', 56, 40, ['IHDR', 'IDAT', 'IEND']))
        self.assertNotIn(b'FictionalCam', crop['data'])
        self.assertEqual(fwr._exif_orientation(crop['data'], 'image/png'), 1)

    def test_mirrored_orientations_run_rotation_and_flip_as_separate_steps(self):
        steps = []

        def converter(args, env, timeout, max_stdout):
            steps.append(tuple(args[1:-3]))
            Path(args[-1]).write_bytes(png_rgb(56, 40, ramp) if '-c' in args else png_rgb(96, 64, ramp))
            return b''
        with patch.object(family_wechat_media, 'bounded_process', side_effect=converter):
            fwr._region_crop(png_rgb(64, 96, lambda x, y: (x, y, 0)), 'image/png', 5, (96, 64), GRID_REGION)
        self.assertEqual(steps, [('-s', 'format', 'png', '-r', '90'), ('-f', 'horizontal'), ('-c', '40', '56', '--cropOffset', '4', '20')])

    @unittest.skipUnless(os.environ.get('FAMILY_REGION_FIXTURES'), '可选：FAMILY_REGION_FIXTURES 指向外部虚构样张目录')
    @needs_sips
    def test_external_fictional_fixtures(self):
        folder = Path(os.environ['FAMILY_REGION_FIXTURES'])
        oracle = json.loads((folder / 'ORACLE.json').read_text())
        self.assertIs(oracle['fictional'], True)
        crop = oracle['crop']
        region = dict(x=crop['x'], y=crop['y'], width=crop['width'], height=crop['height'],
                      natural_width=oracle['display_dimensions'][0], natural_height=oracle['display_dimensions'][1])
        for name, exact in (('phone-upright.png', True), ('phone-rotated.jpg', False)):
            with self.subTest(name):
                original = (folder / name).read_bytes()
                self.assertEqual(hashlib.sha256(original).hexdigest(), oracle['sha256'][name])
                photo = self.upload('外部虚构样张-' + name, original)
                before = self.counts()
                status, out, posts = self.read(photo, region)
                self.assertEqual(status, 200, out)
                self.assertEqual((out['region'], len(posts)), (region, 1))
                decoded = self.sent(posts[0], original)
                self.assertEqual(list(decoded[:2]), oracle['requested_pixels'])
                gx, gy = oracle['green_inside_example']
                self.assertEqual(nearest(decoded[2][gy][gx], (WHITE, GREEN, RED, PURPLE)), GREEN)
                self.assert_phone_crop(decoded, exact=exact)
                self.zero_writes(before, photo, original)


if __name__ == '__main__':
    unittest.main()
