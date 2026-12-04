"""cn-math-taxonomy固定知识包的薄适配：载包校验、数学知识点搜索、同孩原错题的知识点链接与诊断记录。

上游：xiaoyang111222/cn-math-taxonomy@e0f931badaed994fa8e10cfc7a30cdbdffc2dfd5，CC BY-NC 4.0，
AI初稿、未经教师审核。公开仓库只放本清单与适配代码；知识包由家庭本机放入Git忽略目录，
加载时逐文件校验sha256，不在则报“知识包未安装”，原错题/引导/每日待办照常可用。
诊断算法（diagnose/engine.js）在浏览器里原样运行（createSession/nextItem/judgeQuestion/applyAnswer/
summarize/replay），本模块不选题、不判题、不推断掌握：只核对题号属于本次知识点子图、按逐题幂等保存
原答与上游输出，并在“新题再试”时交DeepTutor原LearningService登记/判定（family_deeptutor）。
每道题显示前先登记“已出示”；同孩历次诊断的出示/作答/说明/再试痕迹跨诊断、跨更正保留，独立新题只认从没见过的题。
原错题更正后，旧诊断里DeepTutor已判定的作答经原repair_question(void)作废（组件不可用时记“待作废”）。
家庭SQLite是唯一主数据；上游“掌握/推断掌握”只作本轮线索原样留存，不写成孩子掌握事实。"""
import datetime, hashlib, json, os, re, sqlite3, time, unicodedata
from pathlib import Path

import family_deeptutor

TAXONOMY_SHA = 'e0f931badaed994fa8e10cfc7a30cdbdffc2dfd5'
RAW = f'https://raw.githubusercontent.com/xiaoyang111222/cn-math-taxonomy/{TAXONOMY_SHA}/'
# sha256与字节数已按上游e0f931b的Git tree blob逐字节核对（engine.js blob a35cedd9，47863 B）。
MANIFEST = {
    'diagnose/engine.js': ('b4a48814213a5b50a49c86e39afcc6a6c81142cf4a8243cdfdc55dea397a017e', 47863),
    'data/topics.json': ('003a94a2dc6f5161f46b32f9e61d95c3ece73ec238ced58f6802b3bfe4e95909', 2010398),
    'data/dependencies.json': ('e4c459ea539b2c85ef4a588c6814bbba7d24a7d53252b57c9061d01cf2419bb2', 710228),
    'data/questions.json': ('74f669033e5d47685da4d8e66331188806ff99f415550d6a2e09cc2ade9f1a5c', 6083743),
    'data/id-aliases.json': ('791334fe08835c539ce7dd6afa686dffebba5f810d11ec616b5c5d70a87864fb', 3177),
}
GIT_BLOBS = {'diagnose/engine.js': 'a35cedd9c638762013320b1666fc8160ae1b7bde', 'data/topics.json': 'e13349ef46e60a65decfdf8321c13f1f7d6d5fd8',
             'data/dependencies.json': 'b92df17438d9a2a56697bbfda907ea76977ce365', 'data/questions.json': '2363b2a58c90879cc756e8bfdaffed7397f5af1b',
             'data/id-aliases.json': 'ede2ca50fb5600d2c6dec63e71d27a977e462ce0'}
ENGINE_SHA256 = MANIFEST['diagnose/engine.js'][0]
REVIEW_STATUS = 'AI初稿，未经教师审核'
LINK_STATES = ('confirmed', 'candidate', 'unclear', 'no_match')
WRONG_SOURCE = '错题照片核对'
# AC13 共用派生规则：错题正文含此标注行即“待核（未判定）”，不计答错、知识点、补救或掌握；不新增列/状态表。
PENDING_PREFIX = '待核（未判定，不计答错或掌握）：'


# 识别更正（家长改题面/原答）后的历史标注：旧识别、旧知识点与AI判断只作历史，不算当前。
CORRECTED_PREFIX = '识别已更正（家长）：'
# 家长对待核题的明确核定结果（署名家长，写在同一原记录正文，历史留 revisions）。
VERDICT_PREFIX = '家长核定：'
STILL_WRONG = '按当前题面与原答仍是错题'
NOT_WRONG = '识别误差，不算错题'


def basis_state(note):
    """共用当前依据：'pending' 待核 / 'not_wrong' 家长核定不算错 / 'wrong' 当前仍算错题。列表、计数、知识点、补救同口径。"""
    lines = str(note or '').split('\n')
    if any(line.startswith(PENDING_PREFIX) for line in lines):
        return 'pending'
    if any(line.startswith(VERDICT_PREFIX) and NOT_WRONG in line for line in lines):
        return 'not_wrong'
    return 'wrong'


def pending_reason(note):
    """不计当前答错/知识点/补救/掌握的原因（待核或家长核定不算错）；空字符串表示当前仍算错题。"""
    lines = str(note or '').split('\n')
    for line in lines:
        if line.startswith(PENDING_PREFIX):
            return line[len(PENDING_PREFIX):].strip() or '原因未写明'
    for line in lines:
        if line.startswith(VERDICT_PREFIX) and NOT_WRONG in line:
            return line[len(VERDICT_PREFIX):].strip()
    return ''


def topics_stale(note):
    """识别更正过：旧题面下的知识点提示与AI结论只作历史，核定仍错也不复用。"""
    return any(line.startswith(CORRECTED_PREFIX) for line in str(note or '').split('\n'))


# 订正/复测与原错题的当前依据（AC08/AC13）：错题本（family_agenda.day_view）与学习进展（app.learning_view）同一派生。
# 识别更正真正改了题面/原答之后，之前保存的订正/复测只作历史、不算当前完成；家长核定（仍错/不算错/保留待核）和日期、标题、
# 关联等管理性修改不改依据。依据只读原 revisions 与跟进记录本身，不新增列、表或迁移，不调模型或 DeepTutor，不推断掌握。
FOLLOWUP_STATES = {'订正': '已订正', '复测': '已复测', '独立复测': '已复测'}
_MARKS = (PENDING_PREFIX, VERDICT_PREFIX, CORRECTED_PREFIX)


def basis_text(note):
    """原错题正文本身（题面、原答等）：去掉待核、家长核定、识别已更正这些管理标注行和空白；只有它变了才是改了原题或原作答。"""
    return '\n'.join(s for s in (line.strip() for line in str(note or '').split('\n')) if s and not s.startswith(_MARKS))


def _moment(value, end=False):
    """保存时间（ISO）；只有日期的旧值无法定到时刻，end=True 时按当天最晚算；读不出为 None（不能证明先后）。"""
    text = value.strip() if isinstance(value, str) else ''
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment + datetime.timedelta(days=1, microseconds=-1) if end and len(text) == 10 else moment


def _after(saved, since):
    """跟进最初保存的时间能证明晚于原错题当前依据开始的时间；任一读不出或无法比较即不能证明。"""
    a, b = _moment(saved), _moment(since, end=True)
    return a is not None and b is not None and (a.tzinfo is None) == (b.tzinfo is None) and a > b


def _versions(kept):
    return [v if isinstance(v, dict) else None for v in (_loads(previous) for previous, _ in kept)]


def _loads(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _basis_since(record, kept):
    """这条原错题当前题面/原答依据开始的时间（原值）；从未改过依据为 None。kept 是它的 revisions（previous, changed）按先后。
    相邻两版正文本身不同（或旧版读不出）即改了依据，取那次修订的时间；最早可见的一版已是识别更正后的，取它的保存时间。"""
    chain = _versions(kept) + [record]
    since = (chain[0].get('created') or '') if chain[0] is not None and topics_stale(chain[0].get('note')) else None
    for i, (_, changed) in enumerate(kept):
        before, after = chain[i], chain[i + 1]
        if before is None or after is None or basis_text(before.get('note')) != basis_text(after.get('note')):
            since = changed or ''
    return since


def followup_history(conn, records):
    """只读：识别更正过的原错题（topics_stale）在当前题面/原答依据开始之前保存的订正/复测编号，只作历史。跟进按它自己最早
    一版的保存时间（改过的记录 created 会变，最初的在第一条修订的旧版里）；时间或旧版读不出即不能证明在更正之后。
    更正之后新保存的订正或独立复测照常算当前；从未识别更正的错题不读修订、照旧。不建表、不写。"""
    follow = {}
    for r in records:
        if r.get('followup_kind') in FOLLOWUP_STATES and r.get('related_record_id') is not None:
            follow.setdefault(r['related_record_id'], []).append(r)
    corrected = [r for r in records if r['id'] in follow and r.get('source') == WRONG_SOURCE and topics_stale(r.get('note'))]
    if not corrected:
        return set()
    ids = [r['id'] for r in corrected] + [f['id'] for r in corrected for f in follow[r['id']]]
    kept = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='revisions'").fetchone():
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            for row in conn.execute('SELECT record_id,previous,changed FROM revisions WHERE record_id IN (%s) ORDER BY id'
                                    % ','.join('?' * len(part)), part):
                kept.setdefault(row[0], []).append((row[1], row[2]))
    out = set()
    for r in corrected:
        since = _basis_since(r, kept.get(r['id'], []))
        if since is None:
            continue
        for f in follow[r['id']]:
            first = _versions(kept[f['id']][:1])[0] if kept.get(f['id']) else f
            if not _after((first or {}).get('created'), since):
                out.add(f['id'])
    return out


def mark_followup_basis(conn, records):
    """同一批记录上把 followup_history 的订正/复测标 followup_basis='history'（只读视图，网页与 Mac 同一读法）；原记录不改。"""
    history = followup_history(conn, records)
    for r in records:
        if r['id'] in history:
            r['followup_basis'] = 'history'
    return history


def followup_state(note, followups):
    """一条原错题的唯一当前状态：待核/家长核定不算错优先；否则当前依据下（不是 followup_basis='history'）按保存先后最后一条
    订正/复测；没有就是待订正。followups 已按 (created, id) 排好；旧尝试仍留在历史里，只是不当当前完成或掌握。"""
    now = [f for f in followups if f.get('followup_basis') != 'history']
    state = FOLLOWUP_STATES[now[-1]['followup_kind']] if now else '待订正'
    return {'pending': '待核', 'not_wrong': '不算错'}.get(basis_state(note), state)


RETRY_SOURCE = '知识点诊断·新题再试'
DIAG_LIMIT = 8  # createSession的limit；confirm用上游DEFAULT_CONFIRM=3（连续答对3题）
ANSWER_MAX = 500  # 原答字数上限：超长整笔400拒收，不截断后再保存、比对或交判定
KINDS = ('answer', 'skip', 'unknown')
REQUEST = re.compile(r'^[A-Za-z0-9_-]{16,128}$')


class TaxonomyError(Exception):
    def __init__(self, message, code, status=400):
        super().__init__(message); self.code = code; self.status = status


def pack_dir():
    return Path(os.environ.get('FAMILY_TAXONOMY_DIR') or Path(__file__).resolve().parent / 'knowledge' / f'cn-math-taxonomy-{TAXONOMY_SHA[:7]}')


_VERIFIED, _PACKS = {}, {}


def pack_status(root=None, manifest=None):
    root = Path(root or pack_dir()); problems = []; manifest = manifest or MANIFEST
    for rel, (digest, size) in manifest.items():
        path = root / rel
        if not path.is_file(): problems.append({'file': rel, 'problem': 'missing'}); continue
        st = path.stat(); key = (str(path), st.st_size, st.st_mtime_ns, digest)
        if key not in _VERIFIED:
            _VERIFIED[key] = st.st_size == size and hashlib.sha256(path.read_bytes()).hexdigest() == digest
        if not _VERIFIED[key]: problems.append({'file': rel, 'problem': 'sha256_mismatch'})
    return {'installed': not problems, 'sha': TAXONOMY_SHA, 'review_status': REVIEW_STATUS, 'problems': problems,
            'message': '' if not problems else '知识包未安装或与固定版本不一致；原错题与引导照常可用'}


def load_pack(root=None):
    root = Path(root or pack_dir()); status = pack_status(root)
    if not status['installed']: raise TaxonomyError(status['message'], 'pack_unavailable', 503)
    if str(root) not in _PACKS:
        data = {n: json.loads((root / 'data' / f'{n}.json').read_text(encoding='utf-8')) for n in ('topics', 'dependencies', 'questions')}
        data['by_id'] = {t['id']: t for t in data['topics']}
        data['prereqs'] = {}
        for d in data['dependencies']: data['prereqs'].setdefault(d['topicId'], []).append(d['prerequisiteId'])
        data['qid'] = {q['id']: q for q in data['questions'] if q.get('topicId') in data['by_id']}
        _PACKS[str(root)] = data
    return _PACKS[str(root)]


def engine_bytes(root=None):
    root = Path(root or pack_dir())
    if not pack_status(root)['installed']: raise TaxonomyError('知识包未安装或与固定版本不一致', 'pack_unavailable', 503)
    return (root / 'diagnose' / 'engine.js').read_bytes()


def math_topics(topics):
    return [t for t in topics if str(t.get('id', '')).startswith('cnm_') and t.get('subject') in (None, '', 'math')]


# 查找只为让家长找到候选：标点与空格当分隔，“的/与/和/及/其/之”可省，字母全半角与大小写不计。
SEP = re.compile(r'[^\w]+')
STOP = re.compile(r'[的与和及其之]')
CN_DIGITS = '一二三四五六七八九'
HIGH_SCHOOL = (10, 11, 12, 13, 14)  # 原包高中按教材册（高一、高二必修，选必一至三）分，不按入学年级推哪一册


def _norm(text):
    return STOP.sub('', SEP.sub('', unicodedata.normalize('NFKC', str(text or '')).lower()))


def _covers(word, text):
    """整词在text里，或能切成每段至少两个字、各段都在text里（“有理数加法”=“有理数”+“加法”，家长不必加空格）。"""
    if word in text: return True
    ok = [True] + [False] * len(word)
    for i in range(len(word) - 1):
        if not ok[i] or word[i:i + 2] not in text: continue
        for j in range(i + 2, len(word) + 1):
            if word[i:j] not in text: break
            ok[j] = True
    return ok[-1]


def _tier(words, name, both):
    """名称整词>名称分段>名称或册章整词>名称或册章分段；都不中就不是候选。"""
    for k, (text, whole) in enumerate(((name, True), (name, False), (both, True), (both, False)), 1):
        if all(w in text if whole else _covers(w, text) for w in words): return k
    return None


def child_grades(text):
    """只读家长写明的年级，不按年龄推：七年级/初一/7年级→(7,)，初中→七至九，高中按原包教材册全列；认不出就空。"""
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text or '')))
    num = lambda c: int(c) if c.isdigit() else CN_DIGITS.index(c) + 1
    if re.search(r'高[一二三123]|高中', s): return HIGH_SCHOOL
    m = re.search(r'初中?([一二三123])', s)
    if m: return (6 + num(m.group(1)),)
    if '初中' in s: return (7, 8, 9)
    m = re.search(r'([一二三四五六七八九1-9])年级', s)
    return (num(m.group(1)),) if m else ()


def grade_label(grade, topics=()):
    """原包的年级字段：一至九年级按年级称呼，高中用原包册名（高一、选必一……）。"""
    if 1 <= grade <= 9: return CN_DIGITS[grade - 1] + '年级'
    return next((str(t.get('chapter')).split(' ')[0] for t in topics if t.get('grade') == grade and t.get('chapter')), '') or f'第{grade}册'


def search(topics, query, limit=8, child_grades=(), grade=None):
    """按名称、册章核对家长的日常说法；唯一才给confirmable候选，歧义列候选，无匹配回原材料，不猜。
    孩子写明的年级只把同年级排前，其他年级（可能是先修）照样列出、可按年级看；只是候选，要家长点“就是这个”。"""
    words = [w for w in (STOP.sub('', x) for x in SEP.split(unicodedata.normalize('NFKC', str(query or '')).lower())) if w]
    empty = {'status': 'unclear', 'candidates': [], 'total': 0, 'groups': [], 'grade': grade, 'review_status': REVIEW_STATUS}
    if not words: return empty
    own = tuple(g for g in child_grades or () if type(g) is int)
    hits = []
    for k, t in enumerate(math_topics(topics)):
        name = _norm(t.get('name')); tier = _tier(words, name, name + '\0' + _norm(t.get('chapter')))
        if tier: hits.append((tier, t.get('grade') not in own, k, t))
    found = [h[3] for h in sorted(hits, key=lambda h: h[:3])]
    count = {}
    for t in found:
        if type(t.get('grade')) is int: count[t['grade']] = count.get(t['grade'], 0) + 1
    groups = [{'grade': g, 'label': grade_label(g, found), 'count': count[g], 'child': g in own} for g in sorted(count, key=lambda g: (g not in own, g))]
    if grade is not None: found = [t for t in found if t.get('grade') == grade]
    exact = [t for t in found if t.get('name') == ' '.join(str(query or '').split())]
    chosen = exact if len(exact) == 1 else found
    status = 'none' if not chosen else 'unique' if len(chosen) == 1 else 'ambiguous'
    keep = ('id', 'name', 'grade', 'semester', 'chapter', 'mastery_criteria')
    return dict(empty, status=status, candidates=[{k: t.get(k) for k in keep} for t in chosen[:limit]], total=len(chosen), groups=groups)


def closure(pack, topic_id):
    """目标点及其全部先修（上游engine的subgraph范围）。"""
    seen, stack = set(), [topic_id]
    while stack:
        t = stack.pop()
        if t in seen or t not in pack['by_id']: continue
        seen.add(t); stack.extend(pack['prereqs'].get(t, []))
    return seen


def graph_payload(pack, topic_id):
    """只下发目标点祖先闭包内的原条目（保持上游文件顺序，buildGraph的确定次序不变）。"""
    ids = closure(pack, topic_id)
    return {'topics': [t for t in pack['topics'] if t['id'] in ids],
            'dependencies': [d for d in pack['dependencies'] if d['topicId'] in ids and d['prerequisiteId'] in ids],
            'questions': [q for q in pack['questions'] if q.get('topicId') in ids]}


def question(pack, qid):
    q = pack['qid'].get(qid)
    if q: return q
    m = re.fullmatch(r'(.+)_q1', str(qid or ''))  # 上游buildGraph对无题库点回退的diagnostic_question
    t = pack['by_id'].get(m.group(1)) if m else None
    dq = (t or {}).get('diagnostic_question') or {}
    if t and not t.get('external') and dq.get('question') and not any(x.get('topicId') == t['id'] for x in pack['questions']):
        return {'id': qid, 'topicId': t['id'], 'type': 'legacy', 'prompt': dq['question'], 'answer': dq.get('answer', ''), 'explanation': ''}
    return None


def ensure_schema(conn):
    # 只新增表，不改旧表/旧行。topic_exposures、topic_basis_voids是v3新增：CREATE IF NOT EXISTS，
    # 已建过前4张表的候选库下次打开时原地补建，旧行不需迁移（见_evidence与settle_basis）。
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_links(
        id INTEGER PRIMARY KEY, child_id TEXT NOT NULL, record_id TEXT NOT NULL, record_hash TEXT NOT NULL,
        topic_id TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, pack_sha TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
        request_id TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(child_id, request_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_diagnoses(
        id INTEGER PRIMARY KEY, child_id TEXT NOT NULL, record_id TEXT NOT NULL, record_hash TEXT NOT NULL, topic_id TEXT NOT NULL,
        pack_sha TEXT NOT NULL, engine_sha256 TEXT NOT NULL, opts TEXT NOT NULL, session TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active', version INTEGER NOT NULL DEFAULT 0,
        deeptutor_snapshot TEXT NOT NULL DEFAULT '', request_id TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        UNIQUE(child_id, request_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_diagnosis_items(
        id INTEGER PRIMARY KEY, diagnosis_id INTEGER NOT NULL, seq INTEGER NOT NULL, topic_id TEXT NOT NULL, qid TEXT NOT NULL,
        kind TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', verdict TEXT NOT NULL, engine_result TEXT NOT NULL,
        help TEXT NOT NULL DEFAULT '', payload_hash TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(diagnosis_id, seq))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_retries(
        id INTEGER PRIMARY KEY, diagnosis_id INTEGER NOT NULL, child_id TEXT NOT NULL, record_id TEXT NOT NULL, record_hash TEXT NOT NULL,
        topic_id TEXT NOT NULL, qid TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', taxonomy_verdict TEXT NOT NULL,
        deeptutor TEXT NOT NULL DEFAULT '{}', outcome TEXT NOT NULL, followup_record_id INTEGER, request_id TEXT NOT NULL,
        created_at REAL NOT NULL, UNIQUE(child_id, request_id))''')
    # 每道题先登记“已出示”再显示（诊断题mode=diagnosis；新题再试mode=retry），没提交的题也算见过。
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_exposures(
        id INTEGER PRIMARY KEY, child_id TEXT NOT NULL, record_id TEXT NOT NULL, diagnosis_id INTEGER NOT NULL, pack_sha TEXT NOT NULL,
        qid TEXT NOT NULL, mode TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(child_id, diagnosis_id, qid, mode))''')
    # 原错题更正后对旧诊断DeepTutor快照的作废：pending=待作废（组件不可用，旧结果不当当前，可重试）/voided/nothing。
    conn.execute('''CREATE TABLE IF NOT EXISTS topic_basis_voids(
        id INTEGER PRIMARY KEY, diagnosis_id INTEGER NOT NULL UNIQUE, child_id TEXT NOT NULL, record_id TEXT NOT NULL,
        old_record_hash TEXT NOT NULL, state TEXT NOT NULL, question_ids TEXT NOT NULL DEFAULT '[]', detail TEXT NOT NULL DEFAULT '',
        snapshot_before_sha256 TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL)''')


TOPIC_TABLES = ('topic_links', 'topic_diagnoses', 'topic_diagnosis_items', 'topic_retries', 'topic_exposures', 'topic_basis_voids')


def _tables(conn):
    """已存在的知识点表。读取路径（state/links/_evidence）按它只读：缺表就是还没有记录，不建表、不迁移。"""
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN (%s)" % ','.join('?' * len(TOPIC_TABLES)), TOPIC_TABLES)}


def record_hash(record):
    keep = {k: record.get(k) for k in ('id', 'child_id', 'child', 'subject', 'title', 'note', 'attachments', 'created',
                                       'question', 'answer', 'correction', 'updated_at')}
    return hashlib.sha256(json.dumps(keep, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


BASIS_CHANGED = '原错题已更正，这次诊断的依据已失效；之前的作答作为历史保留，请按更正后的错题重新开始'


def _own(child_id, record):
    if not record or str(record.get('child_id')) != str(child_id):
        raise TaxonomyError('这条错题不属于当前孩子', 'cross_child', 403)


def _link_write(conn, child_id, record, topic_id, state, request_id, topics=None, note=''):
    """同一提交编号只认同一条确认：原样重发读回（返回True），换记录/知识点/状态/备注409零写。"""
    _own(child_id, record)
    if state not in LINK_STATES: raise TaxonomyError('知识点状态不正确', 'bad_state')
    if state in ('confirmed', 'candidate'):
        if not topic_id or (topics is not None and topic_id not in {t['id'] for t in math_topics(topics)}):
            raise TaxonomyError('知识点不在固定数学知识包中', 'unknown_topic')
    elif topic_id: raise TaxonomyError('不明或无匹配时不绑定知识点', 'bad_state')
    if not request_id: raise TaxonomyError('缺少请求编号', 'missing_request')
    ensure_schema(conn)
    fact = (str(record['id']), topic_id or '', state, str(note)[:300])
    with conn:
        prev = conn.execute('SELECT record_id,topic_id,state,note,record_hash FROM topic_links WHERE child_id=? AND request_id=?',
                            (str(child_id), str(request_id))).fetchone()
        if prev is not None:
            if (prev[0], prev[1], prev[2], prev[3]) != fact:
                raise TaxonomyError('这个提交编号已用于另一条知识点确认；请刷新后重新选择', 'request_conflict', 409)
            if prev[4] != record_hash(record): raise TaxonomyError(BASIS_CHANGED, 'basis_changed', 409)
            return True
        conn.execute('INSERT INTO topic_links(child_id,record_id,record_hash,topic_id,state,pack_sha,note,request_id,created_at) '
                     'VALUES(?,?,?,?,?,?,?,?,?)', (str(child_id), str(record['id']), record_hash(record), topic_id or '', state,
                                                   TAXONOMY_SHA, str(note)[:300], str(request_id), time.time()))
    return False


def link(conn, child_id, record, topic_id, state, request_id, topics=None, note=''):
    _link_write(conn, child_id, record, topic_id, state, request_id, topics, note)
    return links(conn, child_id, record)


def links(conn, child_id, record):
    _own(child_id, record)
    now = record_hash(record)
    if 'topic_links' not in _tables(conn): return []  # 只读：冷库没有表就是还没有链接，读取不建表
    rows = conn.execute('SELECT topic_id,state,record_hash,pack_sha,note,created_at FROM topic_links WHERE child_id=? AND record_id=? ORDER BY id',
                        (str(child_id), str(record['id']))).fetchall()
    return [{'topic_id': r[0], 'state': r[1], 'pack_sha': r[3], 'note': r[4], 'created_at': r[5],
             'basis': 'current' if r[2] == now else 'basis_changed'} for r in rows]


# ---------------------------------------------------------------- 原错题入口的诊断流程（HTTP适配）

def wrong_record(app, conn, child_id, record_id):
    """只读原错题；不属于当前孩子时403，此时一张新表都不建。"""
    if not isinstance(child_id, str) or not child_id: raise TaxonomyError('请选择孩子', 'child')
    if type(record_id) is not int or record_id <= 0: raise TaxonomyError('错题记录编号不正确', 'record')
    prof = next((p for p in app.profiles(conn) if p['id'] == child_id), None)
    if prof is None: raise TaxonomyError('请选择孩子', 'child')
    row = conn.execute('SELECT id,child,day,subject,title,note,source,attachments,created FROM records WHERE id=?', (record_id,)).fetchone()
    if row is None: raise TaxonomyError('错题记录不存在', 'not_found', 404)
    if row['child'] != prof['name']: raise TaxonomyError('这条错题不属于当前孩子', 'cross_child', 403)
    if WRONG_SOURCE not in (row['source'] or ''): raise TaxonomyError('只能从原错题进入知识点诊断', 'not_wrong_record')
    if pending_reason(row['note']): raise TaxonomyError('这道题还待核（未判定），先核对题面与原答再诊断', 'pending_review', 409)
    return dict(dict(row), child_id=child_id)


def _fields(obj, allowed, required=()):
    if not isinstance(obj, dict) or set(obj) - set(allowed) or any(k not in obj for k in required):
        raise TaxonomyError('请求字段不正确', 'bad_request')
    rid = obj.get('request_id')
    if 'request_id' in required and (not isinstance(rid, str) or not REQUEST.fullmatch(rid)):
        raise TaxonomyError('提交标识不正确', 'bad_request')


def _answer(obj):
    """原答=保存=幂等比对=判定依据，一字不改；非文字或超长整笔拒收，此时还没读写任何表、没调判定组件。"""
    text = obj['answer']
    if not isinstance(text, str): raise TaxonomyError('原答格式不正确，这一步没有保存', 'bad_answer')
    if len(text) > ANSWER_MAX:
        raise TaxonomyError(f'原答超过{ANSWER_MAX}个字，这一步没有保存；请缩短后再提交，输入框里的原答还在', 'answer_too_long')
    return text


def _diagnosis(conn, child_id, record, diagnosis_id):
    row = conn.execute('SELECT * FROM topic_diagnoses WHERE id=? AND child_id=? AND record_id=?',
                       (diagnosis_id, child_id, str(record['id']))).fetchone() if type(diagnosis_id) is int else None
    if row is None: raise TaxonomyError('这次诊断不属于这道错题', 'not_found', 404)
    return row


def _current(row, record):
    if row['record_hash'] != record_hash(record): raise TaxonomyError(BASIS_CHANGED, 'basis_changed', 409)


def _payload_hash(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _evidence(c, child_id):
    """同孩历次诊断与再试的全部痕迹：题号→{(已出示/已答/看过说明/已再试/出示为新题, 诊断号)}。
    不按原错题版本或单次诊断过滤：重新诊断、更正原错题都洗不掉已见历史；不同孩子互不相干。"""
    ev, have = {}, _tables(c)  # 只读：缺哪张表就是那类痕迹还没有，不建表
    if {'topic_diagnosis_items', 'topic_diagnoses'} <= have:
        for qid, did, helps in c.execute('SELECT i.qid,i.diagnosis_id,i.help FROM topic_diagnosis_items i JOIN topic_diagnoses d ON d.id=i.diagnosis_id '
                                         'WHERE d.child_id=?', (child_id,)):
            ev.setdefault(qid, set()).add(('answered', did))
            if helps: ev[qid].add(('helped', did))
    if 'topic_retries' in have:
        for qid, did in c.execute('SELECT qid,diagnosis_id FROM topic_retries WHERE child_id=?', (child_id,)):
            ev.setdefault(qid, set()).add(('retried', did))
    if 'topic_exposures' in have:
        for qid, did, mode in c.execute('SELECT qid,diagnosis_id,mode FROM topic_exposures WHERE child_id=?', (child_id,)):
            ev.setdefault(qid, set()).add(('offered' if mode == 'retry' else 'shown', did))
    return ev


def _fresh(ev, qid, diagnosis_id):
    """独立新题：这个孩子此前对这题唯一的痕迹，只能是本次诊断把它出示为“新题再试”。"""
    return ev.get(qid) == {('offered', diagnosis_id)}


# 原错题里已经给孩子看过的知识包原题：只认“完整题面作为一个整段”出现在这个孩子自己的错题记录（及其订正/复测记录）里。
# 归一化很窄：NFKC（全角/半角）并去掉空格和制表符，换行保留；数字、算式、知识点都不做近似。整段的边界：前面是开头、换行、
# 空格、冒号或开引号/开括号，后面是结尾、换行、空格或闭引号/闭括号。题面不足8个字符不单独作为身份。认不出就不声称“没见过”。
_PROMPT_BEFORE = set('\n:“「『【[(\'"')
_PROMPT_AFTER = set('\n”」』】])\'"')


def _prompt_chars(text):
    t = unicodedata.normalize('NFKC', str(text or '')); out, gap_before, gap_after, pending = [], [], [], True
    for ch in t:
        if ch in ' \t':
            if gap_after: gap_after[-1] = True
            pending = True; continue
        out.append(ch); gap_before.append(pending); gap_after.append(False); pending = False
    return ''.join(out), gap_before, gap_after


def _prompt_at(p, text):
    t, before, after = text
    i = t.find(p)
    while i >= 0:
        j = i + len(p)
        if (i == 0 or before[i] or t[i - 1] in _PROMPT_BEFORE) and (j == len(t) or after[j - 1] or t[j] in _PROMPT_AFTER): return True
        i = t.find(p, i + 1)
    return False


def prompt_in(prompt, text):
    """这道知识包题的完整题面是否作为一个整段出现在这段已保存的文字里（见上面的窄规则）。"""
    p = _prompt_chars(prompt)[0].strip('\n')
    return len(p) >= 8 and _prompt_at(p, _prompt_chars(text))


def _original_texts(c, record):
    """这道原错题给这个孩子看过的文字：它现在的标题/题面、它此前各版（revisions 里同一孩子的旧行），以及明确关联到它的订正/复测记录
    （related_record_id）和它们同一孩子的旧版。只读，不建表；没有 revisions 表或关系列就少读那一部分。"""
    rows = [dict(record)]
    try: rows += [dict(r) for r in c.execute('SELECT * FROM records WHERE child=? AND related_record_id=?', (record['child'], record['id']))]
    except sqlite3.OperationalError: pass
    texts = [(r['id'], (r.get('title') or '') + '\n' + (r.get('note') or '')) for r in rows]
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='revisions'").fetchone():
        for r in rows:
            for (prev,) in c.execute('SELECT previous FROM revisions WHERE record_id=? ORDER BY id', (r['id'],)):
                try: old = json.loads(prev or '{}')
                except ValueError: continue
                if isinstance(old, dict) and old.get('child') == record['child']:
                    texts.append((r['id'], (old.get('title') or '') + '\n' + (old.get('note') or '')))
    return [(rid, _prompt_chars(t)) for rid, t in texts]


def original_seen(app, c, record, questions):
    """题号 → 这道原错题（含旧版与明确关联的订正/复测）里已整段显示过它的记录编号。只按这道原错题及其关系读，不扫这个孩子或别的孩子的其他记录。"""
    if not questions: return {}
    texts, out = _original_texts(c, record), {}
    for q in questions:
        p = _prompt_chars(q.get('prompt', ''))[0].strip('\n')
        if len(p) < 8: continue
        for rid, text in texts:
            if _prompt_at(p, text): out.setdefault(q['id'], set()).add(rid)
    return out


def _seen(app, c, record, questions):
    """同孩全部已见痕迹（_evidence）再加上这道原错题已整段显示过的原题（original）：选新题和保存再试都按它判断“没见过”。"""
    ev = _evidence(c, record['child_id'])
    for qid, rids in original_seen(app, c, record, questions).items():
        ev.setdefault(qid, set()).update(('original', r) for r in rids)
    return ev


def settle_basis(app, record):
    """原错题更正后：旧诊断里DeepTutor已判定的新题作答，逐题交原LearningService.repair_question(action='void')作废，
    版本核对一致才保存新快照（原attempt保留并标voided）；旧再试行与复测原话不动，只标依据已变。
    组件不可用记pending“待作废”：旧结果同样不当当前结果，下次显式操作时安全重试（同一旧快照、同一turn编号）。
    只在家长显式接受的操作（重新确认知识点、开始新诊断）成功保存之后调用；打开面板（state）只读，不作废也不调组件。"""
    now = record_hash(record)
    with app.connect() as c:
        ensure_schema(c)
        todo = c.execute("SELECT d.id,d.record_hash,d.topic_id,d.version,d.deeptutor_snapshot FROM topic_diagnoses d "
                         "LEFT JOIN topic_basis_voids v ON v.diagnosis_id=d.id WHERE d.child_id=? AND d.record_id=? AND d.record_hash<>? "
                         "AND (v.state IS NULL OR v.state='pending') ORDER BY d.id", (record['child_id'], str(record['id']), now)).fetchall()
        graded = {d[0]: list(dict.fromkeys(r[0] for r in c.execute("SELECT qid FROM topic_retries WHERE diagnosis_id=? AND deeptutor<>'{}' ORDER BY id", (d[0],))))
                  for d in todo}
    for did, old_hash, topic_id, version, before in todo:
        qids, snap, detail, outcome = graded[did], before, [], 'nothing'
        if qids and before:
            try:
                for qid in qids:
                    out = family_deeptutor.call('void', snap, topic={'id': topic_id, 'name': topic_id}, question_id=qid,
                                                reason='原错题已更正，旧依据作废', session_id=f'diag-{did}', turn_id=f'void-{did}-{qid}')
                    snap = out['snapshot']
                    detail.append({'question_id': qid, 'attempts': [a for a in out.get('attempts') or [] if a.get('question_id') == qid]})
                outcome = 'voided'
            except family_deeptutor.DeepTutorUnavailable as exc:
                snap, detail, outcome = before, [{'error': str(exc)}], 'pending'
        with app.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT version FROM topic_diagnoses WHERE id=?', (did,)).fetchone()
            if row is None or row[0] != version: c.rollback(); continue  # 期间有新保存：下次打开再作废，不覆盖
            t = time.time()
            if outcome == 'voided': c.execute('UPDATE topic_diagnoses SET deeptutor_snapshot=?,version=version+1,updated_at=? WHERE id=?', (snap, t, did))
            c.execute('INSERT INTO topic_basis_voids(diagnosis_id,child_id,record_id,old_record_hash,state,question_ids,detail,snapshot_before_sha256,created_at,updated_at) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(diagnosis_id) DO UPDATE SET state=excluded.state,question_ids=excluded.question_ids,'
                      'detail=excluded.detail,updated_at=excluded.updated_at',
                      (did, record['child_id'], str(record['id']), old_hash, outcome, json.dumps(qids), json.dumps(detail, ensure_ascii=False)[:20000],
                       hashlib.sha256((before or '').encode()).hexdigest(), t, t))


def state(app, obj, root=None):
    """统一完整状态：每个写操作都返回它（知识包、链接、诊断、已见题号、图谱），面板不用拼半截状态。"""
    # 只读：打开面板不建表、不作废旧依据、不调判定组件、不登记出示。依据已变的旧诊断原样列为历史；DeepTutor里还没作废的旧判定
    # 标“unsettled”（不当当前结果），作废只在显式重新确认知识点或开始新诊断成功之后进行（settle_basis）。
    _fields(obj, ('child_id', 'record_id'), ('child_id', 'record_id'))
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        now = record_hash(record); ev = _evidence(c, record['child_id']); have = _tables(c)
        try: pack = load_pack(root)
        except (TaxonomyError, OSError, ValueError): pack = None
        # 原错题里已整段显示过的原题也算这个孩子见过（只查这道错题关联知识点的子图里的题）；先并入，再算已见题号与“新题”。
        identity = {'status': 'no_pack', 'qids': []}
        if pack:
            tids = set()
            for table in ('topic_diagnoses', 'topic_links'):
                if table in have:
                    tids |= {r[0] for r in c.execute('SELECT DISTINCT topic_id FROM %s WHERE child_id=? AND record_id=?' % table, (record['child_id'], str(record['id']))) if r[0] in pack['by_id']}
            scope = set().union(*(closure(pack, t) for t in tids)) if tids else set()
            orig = original_seen(app, c, record, [q for q in pack['questions'] if q.get('topicId') in scope]) if scope else {}
            for qid, rids in orig.items(): ev.setdefault(qid, set()).update(('original', r) for r in rids)
            mine = sorted(orig)
            identity = {'status': 'identified' if mine else 'unidentified' if scope else 'no_topic', 'qids': mine}
        voids = {r[0]: {'state': r[1], 'question_ids': json.loads(r[2])} for r in c.execute(
            'SELECT diagnosis_id,state,question_ids FROM topic_basis_voids WHERE child_id=? AND record_id=?', (record['child_id'], str(record['id'])))} if 'topic_basis_voids' in have else {}
        diags = []
        for d in (c.execute('SELECT * FROM topic_diagnoses WHERE child_id=? AND record_id=? ORDER BY id DESC LIMIT 5', (record['child_id'], str(record['id']))).fetchall() if 'topic_diagnoses' in have else []):
            items = [dict(r) for r in c.execute('SELECT seq,topic_id,qid,kind,answer,verdict,engine_result,help FROM topic_diagnosis_items WHERE diagnosis_id=? ORDER BY seq', (d['id'],))]
            for i in items:  # read-only overlay of the same rule; the saved verdict, engine result, session and summary stay as saved
                note = item_doubt(i, pack if d['pack_sha'] == TAXONOMY_SHA else None)
                if note: i.update(stored_verdict=i['verdict'], verdict='manual', replay_result='skip', evidence_note=note)
            retries = [dict(r, deeptutor=json.loads(r['deeptutor'])) for r in c.execute(
                'SELECT id,topic_id,qid,answer,taxonomy_verdict,deeptutor,outcome,followup_record_id,created_at FROM topic_retries WHERE diagnosis_id=? ORDER BY id', (d['id'],))]
            prior = prior_original(c, record) if retries and d['record_hash'] == now else None
            for r in retries:  # read-only overlay; the saved outcome stays in stored_outcome and in the row
                shown, note = evidence_view(r, pack if d['pack_sha'] == TAXONOMY_SHA else None, prior)
                if note: r.update(stored_outcome=r['outcome'], outcome=shown, evidence_note=note)
            shown, offers = [], []
            for qid, mode in (c.execute('SELECT qid,mode FROM topic_exposures WHERE diagnosis_id=? ORDER BY id', (d['id'],)) if 'topic_exposures' in have else ()):
                (offers if mode == 'retry' else shown).append(qid)
            # 当前新题只看本次诊断最近一次出示的那道：它已提交就没有当前新题，不回退到更早出示、未作答的旧题（旧出示行原样保留）
            done = {r['qid'] for r in retries}; offer = offers[-1] if offers and offers[-1] not in done else ''
            void = voids.get(d['id'])
            if void is None and d['record_hash'] != now:  # 还没作废：只读列出，不在打开时作废
                graded = list(dict.fromkeys(r['qid'] for r in retries if r['deeptutor']))
                void = {'state': 'unsettled', 'question_ids': graded} if graded else None
            diags.append({'id': d['id'], 'topic_id': d['topic_id'], 'opts': json.loads(d['opts']), 'state': d['state'], 'version': d['version'],
                          'summary': json.loads(d['summary'] or 'null'), 'items': items, 'retries': retries, 'shown': shown,
                          'retry_offer': {'qid': offer, 'fresh': _fresh(ev, offer, d['id'])} if offer else None,
                          'pack_sha': d['pack_sha'], 'engine_sha256': d['engine_sha256'], 'void': void,
                          'basis': 'current' if d['record_hash'] == now else 'basis_changed'})
        out = {'ok': True, 'record': dict({k: record[k] for k in ('id', 'day', 'subject', 'title', 'note')}, basis=now),
               'links': links(c, record['child_id'], record), 'diagnoses': diags, 'seen_qids': sorted(ev), 'original_identity': identity}
        # 同一道错题已保存的家庭复习、原作业（显式关联，独立错题没有）和家长核对时留下的知识点线索：只读。
        context = app.record_review_context(c, record) if hasattr(app, 'record_review_context') else {}
        hint, terms = context.pop('topic_hint', ''), context.pop('diagnosis_terms', [])
        out.update(context)
        math = bool(pack) and (not record['subject'] or '数学' in record['subject'])
        own = child_grades(next((p.get('grade') for p in app.profiles(c) if p['id'] == record['child_id']), '')) if math else ()

        def look(text):  # 原知识包检索；候选不是确认，不自动关联；非数学或没有知识包就没有候选
            found = search(pack['topics'], text[:60], child_grades=own) if math else {'status': 'none', 'candidates': []}
            return {'text': text, 'status': found['status'], 'candidates': found['candidates'][:5]}
        if hint: out['hint'] = look(hint)
        # 已保存的当前诊断引用了这道原错题（record:编号）时，它对这题提到的知识点名称，同样只读检索成候选
        out['diagnosis_hints'] = [dict(look(t['name']), created=t['created'], subject=t['subject']) for t in terms]
    status = pack_status(root)
    out.update(pack=status, deeptutor=family_deeptutor.status())
    if status['installed']:
        pack = load_pack(root)
        topic_ids = {d['topic_id'] for d in diags} | {l['topic_id'] for l in out['links'] if l['topic_id']}
        out['topics'] = {t: {k: pack['by_id'][t].get(k) for k in ('id', 'name', 'grade', 'semester', 'chapter')} for t in topic_ids if t in pack['by_id']}
        current = [d for d in diags if d['basis'] == 'current']
        target = current[0]['topic_id'] if current else next((l['topic_id'] for l in reversed(out['links']) if l['state'] == 'confirmed' and l['basis'] == 'current'), '')
        if target in pack['by_id']: out['graph'] = dict(graph_payload(pack, target), target=target)
    return out


def _base(obj):
    return {'child_id': obj['child_id'], 'record_id': obj['record_id']}


def search_record(app, obj, root=None):
    _fields(obj, ('child_id', 'record_id', 'query', 'grade'), ('child_id', 'record_id', 'query'))
    grade = obj.get('grade')
    if not isinstance(obj['query'], str) or grade is not None and (type(grade) is not int or not 1 <= grade <= 30):
        raise TaxonomyError('请求字段不正确', 'bad_request')
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        own = child_grades(next((p.get('grade') for p in app.profiles(c) if p['id'] == obj['child_id']), ''))
    if record['subject'] and '数学' not in record['subject']:
        return {'status': 'none', 'candidates': [], 'total': 0, 'message': '固定知识包只覆盖数学；这道错题请回原题和原材料核对'}
    return dict(search(load_pack(root)['topics'], obj['query'][:60], child_grades=own, grade=grade), child_grades=list(own))


def link_record(app, obj, root=None):
    _fields(obj, ('child_id', 'record_id', 'topic_id', 'state', 'request_id', 'note'), ('child_id', 'record_id', 'state', 'request_id'))
    topics = load_pack(root)['topics'] if obj['state'] in ('confirmed', 'candidate') else None
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        replayed = _link_write(c, obj['child_id'], record, obj.get('topic_id') or '', obj['state'], obj['request_id'], topics, obj.get('note') or '')
    if not replayed: settle_basis(app, record)  # 家长显式重新确认后才作废旧依据；失败的请求在上面已拒绝，零写
    return dict(state(app, _base(obj), root), replayed=replayed)


def start(app, obj, root=None):
    _fields(obj, ('child_id', 'record_id', 'topic_id', 'request_id'), ('child_id', 'record_id', 'topic_id', 'request_id'))
    pack = load_pack(root)
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        ensure_schema(c); c.execute('BEGIN IMMEDIATE')
        prev = c.execute('SELECT record_id,topic_id FROM topic_diagnoses WHERE child_id=? AND request_id=?', (record['child_id'], obj['request_id'])).fetchone()
        if prev is not None:
            if (prev[0], prev[1]) != (str(record['id']), obj['topic_id']):
                raise TaxonomyError('这个提交编号已用于另一次诊断；请刷新后重新开始', 'request_conflict', 409)
        else:
            current = [l for l in links(c, record['child_id'], record) if l['basis'] == 'current']
            if not current or current[-1]['state'] != 'confirmed' or current[-1]['topic_id'] != obj['topic_id'] or obj['topic_id'] not in pack['by_id']:
                raise TaxonomyError('请先在这道错题上确认一个数学知识点', 'topic_not_confirmed', 409)
            now = time.time(); opts = {'limit': DIAG_LIMIT, 'seed': obj['request_id']}
            c.execute('INSERT INTO topic_diagnoses(child_id,record_id,record_hash,topic_id,pack_sha,engine_sha256,opts,request_id,created_at,updated_at) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?)', (record['child_id'], str(record['id']), record_hash(record), obj['topic_id'], TAXONOMY_SHA,
                                                      ENGINE_SHA256, json.dumps(opts), obj['request_id'], now, now))
    if prev is None: settle_basis(app, record)  # 显式开始新诊断成功之后才作废依据已变的旧诊断
    return dict(state(app, _base(obj), root), replayed=prev is not None)


def answer(app, obj, root=None):
    """逐题保存：同一序号同一内容重放不重复写；同序号不同内容409。题号须属于本次知识点子图。"""
    keys = ('child_id', 'record_id', 'diagnosis_id', 'seq', 'topic_id', 'qid', 'kind', 'answer', 'verdict', 'engine_result', 'session', 'summary')
    _fields(obj, keys, keys)
    text = _answer(obj)  # 先于任何读写和比对
    kind, verdict, result = obj['kind'], obj['verdict'], obj['engine_result']
    expected = verdict if verdict in ('correct', 'wrong') else 'skip'
    if kind not in KINDS or (kind == 'answer') != (verdict in ('correct', 'wrong', 'manual')) or (kind != 'answer' and verdict != 'skip') or result != expected:
        raise TaxonomyError('作答结果不一致：只有判对/判错进入上游计分，待核/跳过/不会都按上游skip保存', 'bad_result')
    session, summary = obj['session'], obj['summary']
    last = (session.get('answers') or [None])[-1] if isinstance(session, dict) else None
    if (type(obj['seq']) is not int or not isinstance(last, dict) or len(session['answers']) != obj['seq'] or last.get('qid') != obj['qid']
            or last.get('id') != obj['topic_id'] or last.get('result') != result or not isinstance(summary, dict)):
        raise TaxonomyError('上游会话与本题不一致，请刷新后从已保存的作答继续', 'bad_session', 409)
    blob = json.dumps(session, ensure_ascii=False); sblob = json.dumps(summary, ensure_ascii=False)
    if len(blob) > 60000 or len(sblob) > 30000: raise TaxonomyError('会话过大', 'bad_session')
    pack = load_pack(root)
    q = question(pack, obj['qid'])
    fact = {k: obj[k] for k in ('seq', 'topic_id', 'qid', 'kind', 'answer', 'verdict', 'engine_result')}
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        ensure_schema(c); c.execute('BEGIN IMMEDIATE')
        d = _diagnosis(c, record['child_id'], record, obj['diagnosis_id'])
        old = c.execute('SELECT payload_hash FROM topic_diagnosis_items WHERE diagnosis_id=? AND seq=?', (d['id'], obj['seq'])).fetchone()
        if old:
            if old[0] != _payload_hash(fact): raise TaxonomyError('这一题已保存为不同的作答；请刷新查看已保存内容', 'item_conflict', 409)
            _current(d, record)  # 依据已变时，原样重发也不冒充当前作答
            c.rollback()
            return dict(state(app, _base(obj), root), replayed=True)
        _current(d, record)
        count = c.execute('SELECT count(*) FROM topic_diagnosis_items WHERE diagnosis_id=?', (d['id'],)).fetchone()[0]
        if obj['seq'] != count + 1: raise TaxonomyError('请按顺序保存作答；刷新后从已保存的作答继续', 'out_of_order', 409)
        if count >= json.loads(d['opts'])['limit']: raise TaxonomyError('本次诊断已到题量上限', 'limit_reached', 409)
        if q is None or q['topicId'] != obj['topic_id'] or obj['topic_id'] not in closure(pack, d['topic_id']):
            raise TaxonomyError('题号不属于这次知识点范围', 'qid_outside_scope')
        c.execute('INSERT INTO topic_diagnosis_items(diagnosis_id,seq,topic_id,qid,kind,answer,verdict,engine_result,payload_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (d['id'], obj['seq'], obj['topic_id'], obj['qid'], kind, text, verdict, result, _payload_hash(fact), time.time()))
        c.execute('UPDATE topic_diagnoses SET session=?,summary=?,state=?,version=version+1,updated_at=? WHERE id=?',
                  (blob, sblob, 'finished' if summary.get('finished') else 'active', time.time(), d['id']))
    return state(app, _base(obj), root)


def mark(app, obj, root=None):
    """暂停；记“这题看过说明/引导”（帮助只挂在这一题上）；或在显示前登记“已出示”（诊断题/新题再试）。重复点击幂等。"""
    _fields(obj, ('child_id', 'record_id', 'diagnosis_id', 'action', 'seq', 'qid', 'mode'), ('child_id', 'record_id', 'diagnosis_id', 'action'))
    action = obj['action']
    if action not in ('pause', 'help_explanation', 'help_guided', 'shown'): raise TaxonomyError('操作不正确', 'bad_request')
    if action == 'shown' and (obj.get('mode') not in ('diagnosis', 'retry') or not isinstance(obj.get('qid'), str)): raise TaxonomyError('操作不正确', 'bad_request')
    pack = load_pack(root) if action == 'shown' else None
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        ensure_schema(c); c.execute('BEGIN IMMEDIATE')
        d = _diagnosis(c, record['child_id'], record, obj['diagnosis_id'])
        if action == 'pause':
            c.execute("UPDATE topic_diagnoses SET state='paused',updated_at=? WHERE id=? AND state='active'", (time.time(), d['id']))
        elif action == 'shown':
            _current(d, record)
            q = question(pack, obj['qid'])
            if q is None or q['topicId'] not in closure(pack, d['topic_id']): raise TaxonomyError('题号不属于这次知识点范围', 'qid_outside_scope')
            known = c.execute('SELECT 1 FROM topic_exposures WHERE diagnosis_id=? AND qid=? AND mode=?', (d['id'], q['id'], obj['mode'])).fetchone()
            if obj['mode'] == 'retry' and known is None:
                if not c.execute('SELECT 1 FROM topic_diagnosis_items WHERE diagnosis_id=?', (d['id'],)).fetchone():
                    raise TaxonomyError('先做至少一题诊断，再独立再试新题', 'no_items', 409)
                if q['id'] in _seen(app, c, record, [q]):  # including the original wrong record that already showed it
                    raise TaxonomyError('这题此前出现过、答过或看过说明，不能当新题；请换一道没见过的', 'not_new', 409)
            if known is None:
                c.execute('INSERT INTO topic_exposures(child_id,record_id,diagnosis_id,pack_sha,qid,mode,created_at) VALUES(?,?,?,?,?,?,?)',
                          (record['child_id'], str(record['id']), d['id'], d['pack_sha'], q['id'], obj['mode'], time.time()))
        else:
            item = c.execute('SELECT id,help FROM topic_diagnosis_items WHERE diagnosis_id=? AND seq=?', (d['id'], obj.get('seq'))).fetchone()
            if item is None: raise TaxonomyError('请先保存这一题的作答，再看说明', 'not_found', 404)
            helps = sorted(set(filter(None, item['help'].split(','))) | {action[5:]})
            c.execute('UPDATE topic_diagnosis_items SET help=? WHERE id=?', (','.join(helps), item['id']))
    return state(app, _base(obj), root)


def _dt_question(q):
    kind = {'choice': 'choice', 'numeric': 'short', 'short': 'short', 'legacy': 'short'}.get(q.get('type'))
    return None if kind is None or not str(q.get('answer') or '') else {
        'question_id': q['id'], 'prompt': q.get('prompt', ''), 'question_type': kind, 'expected_answer': str(q['answer'])}


_ANSWER_LEAD = re.compile(r'\s*答\s*[：:]\s*')
_HELD = {'correct': '自动核对判的“对”没有被证实', 'wrong': '自动核对判的“错”没有被证实'}


def numeric_evidence(q, answer):
    """(state, detail) for one saved answer to one pack question by family_llm's exact reading (_ref_values/_ref_compare:
    whole plain decimals with units, metric shifts, no rounding); detail says why in a few words.
    'not_numeric': a choice, or a text question whose standard is no number: the components' result stands, as before.
    'agree': the whole answer is proved equal: same value and unit, a metric shift, a unit the bare standard lacks that the
    question asks for (「多少元」 for 4.3元), or the standard's own text. One leading 「答：」 is set aside for this reading only;
    answer and standard are read whole, never cut or changed. 'contradicts': proved unequal (another number, also under the
    asked or the standard's unit). 'unread' (not wholly a number and unit: words, a fraction, an expression), 'unsupported'
    (a numeric standard this cannot read) and 'unproven' (a unit nothing proves, e.g. 43角 or 4.3角 for a 元 question) prove
    neither way."""
    import family_llm
    q = q or {}; standard = str(q.get('answer') or ''); text = str(answer if answer is not None else '')
    lead = _ANSWER_LEAD.match(text); body = text[lead.end():] if lead else text
    theirs = family_llm._ref_values(standard)
    if q.get('type') == 'choice' or (q.get('type') != 'numeric' and not theirs): return 'not_numeric', ''
    if standard.strip() and unicodedata.normalize('NFKC', body).strip() == unicodedata.normalize('NFKC', standard).strip(): return 'agree', ''
    if not theirs: return 'unsupported', '这道题的标准答案不是本核对能完整读成数和单位的写法'
    mine = family_llm._ref_values(body)
    if not mine: return 'unread', '孩子原答不能完整读成数和单位（如还有其他文字、分数或算式）'
    relation = family_llm._ref_compare(mine, theirs)
    if relation == 'same': return 'agree', ''
    asked = lambda unit: re.search('(?:多少|几)' + re.escape(unit) + r'(?![^\W\d_])', str(q.get('prompt') or '')) is not None
    if len(mine) == len(theirs) and not any(t[3] for t in theirs) and all(not m[3] or asked(m[3]) for m in mine):
        return ('agree', '') if all(m[:3] == t[:3] for m, t in zip(mine, theirs)) else ('contradicts', '孩子原答的数与标准答案不一致')
    if relation == 'different': return 'contradicts', '孩子原答的数或单位与标准答案不一致'
    units = '、'.join(dict.fromkeys(m[3] for m in mine if m[3]))
    return 'unproven', ('孩子原答写的单位“%s”' % units if units else '孩子原答没写单位') + '，标准答案和题目所问都没有证实这个单位'


def verdict_doubt(q, answer, verdict):
    """Why a component verdict 'correct'/'wrong' cannot stand as current evidence for this answer, or ''. A 对 stands only when
    numeric_evidence agrees and a 错 only when it contradicts; choice/text questions keep the components' result. Anything else
    (proved equal under a 错, unread, unsupported, unproven) is for a parent to check: never a blind 对 or an arbitrary 错."""
    if verdict not in ('correct', 'wrong'): return ''
    state, detail = numeric_evidence(q, answer)
    if state == 'not_numeric' or state == ('agree' if verdict == 'correct' else 'contradicts'): return ''
    return (detail or '孩子原答与标准答案的数和单位一致') + '；' + _HELD[verdict] + '，现在待家长核对。'


def unit_doubt(q, answer):
    """verdict_doubt for a 对 (the 0dc3a835 name)."""
    return verdict_doubt(q, answer, 'correct')


def item_doubt(item, pack):
    """Read only: why one saved diagnosis answer's 对/错 cannot stand as current evidence (verdict_doubt on the pinned pack's own
    question), or ''. Without a readable pack or question the item stays as saved; the panel cannot replay it without the pack."""
    if item.get('kind') != 'answer' or item.get('verdict') not in ('correct', 'wrong') or not pack: return ''
    try: q = question(pack, item.get('qid'))
    except (KeyError, TypeError, AttributeError): return ''
    return verdict_doubt(q, item.get('answer'), item['verdict']) if q is not None and q.get('topicId') == item.get('topic_id') else ''


ORIGINAL_SEEN = '这道题的完整题面在原错题里已经出现过（是原题），不是独立新题；当时保存的结果只作历史，不算当前独立证据。'


def prior_original(c, record):
    """一道原错题在它某次新题再试保存时已经给孩子看过的文字，只用于依据仍是现在这一版的再试（record_hash 相同，原错题那时就是这一版）：
    现在的标题/题面，以及它同一孩子的旧版（revisions）。不读关联的订正/复测记录：再试自己生成的复测记录里本来就有这道题，
    不能当成此前见过。只读，不建表。"""
    texts = [(record.get('title') or '') + '\n' + (record.get('note') or '')]
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='revisions'").fetchone():
        for (prev,) in c.execute('SELECT previous FROM revisions WHERE record_id=? ORDER BY id', (record['id'],)):
            try: old = json.loads(prev or '{}')
            except ValueError: continue
            if isinstance(old, dict) and old.get('child') == record.get('child'):
                texts.append((old.get('title') or '') + '\n' + (old.get('note') or ''))
    return [_prompt_chars(t) for t in texts]


def evidence_view(row, pack, original=None):
    """Read only: (outcome, note) one saved new-question attempt counts as now; the panel, the lists and the progress basis all
    read this one rule. A saved independent pass or miss stays current only while its question is readable from the pinned pack
    (the caller passes the pack only for the diagnosis's own pack version), both saved verdicts read and agree with it, and
    verdict_doubt lets that verdict stand; otherwise it counts as parent_check with the reason, while the stored row, raw answer,
    both verdicts, ids and any record it wrote stay exactly as saved. A stored parent_check whose two verdicts agree gets
    verdict_doubt's reason; every other outcome is as saved. Nothing is judged, called or written."""
    outcome = row.get('outcome')
    if outcome not in ('independent_correct', 'independent_wrong', 'parent_check'): return outcome, ''
    dt = row.get('deeptutor')
    try: dt = json.loads(dt or '{}') if isinstance(dt, str) else dt
    except ValueError: dt = None
    verdict = row.get('taxonomy_verdict')
    agreed = isinstance(dt, dict) and verdict in ('correct', 'wrong') and dt.get('is_correct') is (verdict == 'correct')
    try: q = question(pack, row.get('qid')) if pack else None
    except (KeyError, TypeError, AttributeError): q = None  # a pack this cannot index reads as an unreadable question: pending
    readable = q is not None and q.get('topicId') == row.get('topic_id')
    if outcome == 'parent_check': return outcome, (verdict_doubt(q, row.get('answer'), verdict) if agreed and readable else '')
    if not readable: return 'parent_check', '知识包现在读不到这道题或版本不同，当时的结果核对不了。'
    # original (prior_original): the original wrong record already showed this question's complete prompt before the attempt.
    if original:
        p = _prompt_chars(q.get('prompt', ''))[0].strip('\n')
        if len(p) >= 8 and any(_prompt_at(p, t) for t in original): return 'not_new', ORIGINAL_SEEN
    if not agreed or (verdict == 'correct') != (outcome == 'independent_correct'): return 'parent_check', '这条记录保存的两项核对结果读不全或不一致，当时的结果核对不了。'
    note = verdict_doubt(q, row.get('answer'), verdict)
    return ('parent_check', note) if note else (outcome, '')


def _same_retry(prev, mine, record):
    """提交编号绑定 原错题/诊断/题号/原答/上游判定 与当时的原错题版本。"""
    if (prev['record_id'], prev['diagnosis_id'], prev['qid'], prev['answer'], prev['taxonomy_verdict']) != mine:
        raise TaxonomyError('这个提交编号已用于不同的作答；已保存的原答不变，请刷新查看', 'request_conflict', 409)
    if prev['record_hash'] != record_hash(record): raise TaxonomyError(BASIS_CHANGED, 'basis_changed', 409)


def _retry_note(q, topic, text, verdict, is_correct):
    """The one wording retry() saves for an independent new attempt; retry_views() only compares a record to it."""
    return '\n'.join([f"新题（{REVIEW_STATUS}）：{q.get('prompt', '')}", f"孩子作答：{text}",
                      f"题库核对：{ {'correct': '对', 'wrong': '错'}[verdict] }；复核结果：{'对' if is_correct else '错'}（独立作答，两项检查一致）",
                      f"知识点：{topic.get('name', '')}（{q['topicId']}，知识包{TAXONOMY_SHA[:7]}）",
                      '这题此前各次诊断都没出示、没答过、没看过说明；一次结果不等于掌握。'])


def retry_views(conn, records, profile_ids, root=None):
    """Read-only short view of saved new-question attempts for the web and Mac lists alike. Found only through the explicit
    topic_retries.followup_record_id; the original wrong record's record_hash and voids decide current or history, as in
    task_progress. The question and topic name come from the fixed pack by the saved qid/topic_id, the child's answer is
    the saved one; record text is compared whole with what retry() wrote, never parsed. A missing/other pack, unreadable
    original or changed text keeps the record's own text shown. Nothing is written, settled, judged or called."""
    ids = [r['id'] for r in records if r.get('source') == RETRY_SOURCE and r.get('followup_kind') == '复测']
    if not ids: return {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('topic_diagnoses','topic_retries','topic_basis_voids')")}
    if not {'topic_diagnoses', 'topic_retries'} <= tables: return {}
    try: pack = load_pack(root)
    except (TaxonomyError, OSError, ValueError): pack = None
    by_id, out = {r['id']: r for r in records}, {}
    for rid in ids:
        rec = by_id[rid]; rows = conn.execute('SELECT * FROM topic_retries WHERE followup_record_id=?', (rid,)).fetchall()
        if len(rows) != 1 or rows[0]['outcome'] not in ('independent_correct', 'independent_wrong'): continue
        a = rows[0]; child_id = profile_ids.get(rec.get('child'))
        if child_id is None or child_id != a['child_id']: continue
        wrong = conn.execute('SELECT id,child,day,subject,title,note,source,attachments,created FROM records WHERE id=?', (int(a['record_id']),)).fetchone()
        if wrong is not None and wrong['child'] != rec.get('child'): continue
        d = conn.execute('SELECT pack_sha FROM topic_diagnoses WHERE id=?', (a['diagnosis_id'],)).fetchone()
        try: dt = json.loads(a['deeptutor'] or '{}')
        except ValueError: dt = {}
        correct = a['outcome'] == 'independent_correct'
        q = question(pack, a['qid']) if pack else None; topic = pack['by_id'].get(a['topic_id']) if pack else None
        known = bool(q and topic and d and d['pack_sha'] == TAXONOMY_SHA and wrong is not None and q.get('topicId') == a['topic_id']
                     and a['taxonomy_verdict'] in ('correct', 'wrong') and isinstance(dt.get('is_correct'), bool))
        same = known and (rec.get('note') or '').strip() == _retry_note(q, topic, a['answer'], a['taxonomy_verdict'], dt['is_correct']).strip()
        # Only a changed original or a recorded void proves a correction; an unreadable original proves neither.
        voided = 'topic_basis_voids' in tables and conn.execute('SELECT 1 FROM topic_basis_voids WHERE diagnosis_id=?', (a['diagnosis_id'],)).fetchone() is not None
        stale = voided or (wrong is not None and a['record_hash'] != record_hash({k: wrong[k] for k in wrong.keys()} | dict(child_id=child_id)))
        shown, doubt = evidence_view(dict(a), pack, prior_original(conn, dict(wrong)) if wrong is not None and not stale else None) if known and d['pack_sha'] == TAXONOMY_SHA else (a['outcome'], '')
        seen = shown == 'not_new'  # the original already showed it: history, not a parent check
        missing = wrong is None and not stale
        lines = ([['题目', f"{q.get('prompt', '')}（{REVIEW_STATUS}）"]] if known else []) + [['孩子原答', a['answer']],
                 ['当时结果' if stale or wrong is None or doubt else '本次结果', ('对' if correct else '错') + ' · ' + (rec.get('assistance') or '独立作答') + ' · 题库核对与复核一致']]
        lines += ([['知识点', topic.get('name', '')]] if known else []) + ([['原错题', wrong['title'] or '未写标题']] if wrong is not None else [])
        status = (['原错题当前读不到，不能确认这次结果是否仍对应它；下面保留这条记录原文和当时保存的结果。'] if missing else
                  ['原错题当前读不到；下面保留这条记录的原文。'] if wrong is None else [] if known else ['知识包当前读不到或版本不同，题目依据不明；下面保留这条记录的原文。'])
        if known and not same: status.append('这条记录保存后改过文字；下面保留当前原文。')
        if stale: status.append('原错题之后已更正，这次结果只作历史，不算当前进展。')
        elif doubt: status.append(doubt)
        verdicts = {'correct': '对', 'wrong': '错'}
        trace = ' · '.join(x for x in [f"题号{a['qid']}", a['topic_id'], f"知识包{(d['pack_sha'] if d else '')[:7] or '未知'}",
                                       f"判定组件{str(dt.get('deeptutor_sha') or '')[:7]}" if dt.get('deeptutor_sha') else '',
                                       f"题库核对{verdicts.get(a['taxonomy_verdict'], '未知')}、复核{'对' if dt.get('is_correct') is True else '错' if dt.get('is_correct') is False else '未知'}"] if x)
        out[rid] = dict(state='history' if stale or doubt else 'current' if same else 'unclear' if not known else 'edited', lines=lines, review=bool(doubt and not stale and not seen),
                        status=' '.join(status), show_note=not same, wrong_id=a['record_id'] if wrong is not None else None, trace=trace,
                        next='需要时按更正后的错题在原错题卡重新诊断。' if stale else
                        '这次再试的是原错题里出现过的原题，不算独立新题；之后再独立做一道没见过的同类题。' if seen else
                        '请家长对照题目和孩子原答核对；核对前这次只是当时结果，现在待核，不算当前进展。' if doubt else
                        '原错题恢复可读前，这次结果只按当时保存的原文看待，不算当前进展。' if missing else
                        '知识包或这道题现在读不到，这次只是当时结果，现在待核，不算当前进展。' if not known else
                        '一次答对还不等于掌握；之后再独立做一道没见过的同类题。' if correct else '这题还没做对；回原错题卡看说明，再继续诊断或另试一道新题。')
    return out


def retry(app, obj, root=None):
    """帮助之后的新题再试：这题须先由面板登记为本次诊断的“新题再试”出示，且同孩历次诊断从没出示、作答、
    看过说明或再试过；DeepTutor原register_question/grade_interaction登记并判定。题库核对（上游judgeQuestion）
    与DeepTutor复核一致且判为独立才写“复测”原记录；见过的题记not_new，不调判定组件。"""
    keys = ('child_id', 'record_id', 'diagnosis_id', 'qid', 'answer', 'verdict', 'request_id')
    _fields(obj, keys, keys)
    text = _answer(obj)  # 先于任何读写、比对和判定
    if obj['verdict'] not in ('correct', 'wrong', 'manual'): raise TaxonomyError('题库核对结果不正确', 'bad_result')
    pack = load_pack(root)
    mine = (str(obj['record_id']), obj['diagnosis_id'], obj['qid'], text, obj['verdict'])
    with app.connect() as c:
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        ensure_schema(c)
        prev = c.execute('SELECT * FROM topic_retries WHERE child_id=? AND request_id=?', (record['child_id'], obj['request_id'])).fetchone()
        if prev is None:
            d = _diagnosis(c, record['child_id'], record, obj['diagnosis_id']); _current(d, record)
            ev = _evidence(c, record['child_id']); version, snapshot = d['version'], d['deeptutor_snapshot']
            seen = _seen(app, c, record, [x for x in [question(pack, obj['qid'])] if x])  # + the original record that already showed it
    if prev is not None:
        _same_retry(prev, mine, record)
        return dict(state(app, _base(obj), root), replayed=True)
    q = question(pack, obj['qid'])
    if q is None or q['topicId'] not in closure(pack, d['topic_id']): raise TaxonomyError('题号不属于这次知识点范围', 'qid_outside_scope')
    if q['id'] not in ev: raise TaxonomyError('这道题还没有在面板上出示为新题；请刷新后点“独立再试一道新题”', 'retry_not_offered', 409)
    fresh = _fresh(seen, q['id'], d['id'])  # offered here (ev) is still required above; the original record makes it not new
    dt = {}; outcome = 'parent_check'
    if not fresh:
        outcome = 'not_new'  # 此前出示/答过/看过说明/再试过：不算独立，不调判定器
    elif obj['verdict'] != 'manual' and _dt_question(q):
        topic = {'id': d['topic_id'], 'name': pack['by_id'][d['topic_id']].get('name', '')}
        session = f"diag-{d['id']}"
        reg = family_deeptutor.call('register', snapshot, topic=topic, question=_dt_question(q), session_id=session, turn_id=obj['request_id'] + '-q')
        graded = family_deeptutor.call('grade', reg['snapshot'], topic=topic, question_id=q['id'], answer=text,
                                       session_id=session, turn_id=obj['request_id'] + '-a')
        result = (graded.get('interaction') or {}).get('result') or {}
        dt = {'is_correct': result.get('is_correct'), 'independent': result.get('independent'), 'replayed': graded.get('replayed'),
              'deeptutor_sha': graded.get('deeptutor_sha'), 'snapshot': graded['snapshot']}
        agreed = isinstance(dt['is_correct'], bool) and (obj['verdict'] == 'correct') == dt['is_correct']
        outcome = ('not_independent' if dt['independent'] is not True else
                   'parent_check' if not agreed else 'independent_correct' if dt['is_correct'] else 'independent_wrong')
        if outcome.startswith('independent_') and verdict_doubt(q, text, 'correct' if dt['is_correct'] else 'wrong'): outcome = 'parent_check'  # both raw verdicts are still saved
    with app.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        record = wrong_record(app, c, obj['child_id'], obj['record_id'])
        prev = c.execute('SELECT * FROM topic_retries WHERE child_id=? AND request_id=?', (record['child_id'], obj['request_id'])).fetchone()
        if prev is not None:
            c.rollback(); _same_retry(prev, mine, record)
            return dict(state(app, _base(obj), root), replayed=True)
        d = _diagnosis(c, record['child_id'], record, obj['diagnosis_id']); _current(d, record)
        if d['version'] != version or _fresh(_seen(app, c, record, [q]), q['id'], d['id']) != fresh:
            raise TaxonomyError('这次诊断刚有新的保存，请刷新后再提交；原答还在输入框里', 'diagnosis_changed', 409)
        followup = None
        if outcome.startswith('independent_'):
            topic = pack['by_id'][q['topicId']]
            note = _retry_note(q, topic, text, obj['verdict'], dt['is_correct'])
            saved = app.save_record(dict(child=record['child'], day=time.strftime('%Y-%m-%d'), category='学习进展', subject=record['subject'] or '数学',
                                         title=('新题再试 · ' + (record['title'] or '错题'))[:200], note=note, source=RETRY_SOURCE,
                                         related_record_id=record['id'], followup_kind='复测', assistance='独立尝试',
                                         practice_relation='相近的新题或新片段', request_key=('tdr-' + obj['request_id'])[:128]), connection=c)
            followup = saved.get('record_id')
        snap = dt.pop('snapshot', None)
        c.execute('INSERT INTO topic_retries(diagnosis_id,child_id,record_id,record_hash,topic_id,qid,answer,taxonomy_verdict,deeptutor,outcome,followup_record_id,request_id,created_at) '
                  'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (d['id'], record['child_id'], str(record['id']), record_hash(record), q['topicId'], q['id'],
                                                        text, obj['verdict'], json.dumps(dt), outcome, followup, obj['request_id'], time.time()))
        c.execute('UPDATE topic_diagnoses SET deeptutor_snapshot=?,version=version+1,updated_at=? WHERE id=?', (snap or snapshot, time.time(), d['id']))
    return state(app, _base(obj), root)


ROUTES = {'/api/topic/state': state, '/api/topic/search': search_record, '/api/topic/link': link_record,
          '/api/topic/diagnosis/start': start, '/api/topic/diagnosis/answer': answer, '/api/topic/diagnosis/mark': mark,
          '/api/topic/diagnosis/retry': retry}
