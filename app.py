"""Local family dashboard. Run: python3 app.py; private data stays outside Git."""
import copy
import datetime as dt
import json
import io
import math
import os
from pathlib import Path
import re
import secrets
import hashlib
import gzip
import time
import traceback
from collections import OrderedDict
from functools import lru_cache
import sqlite3
import subprocess
import wave
import tempfile
import zipfile
import family_llm
import family_growth
import family_motivation
import family_assistant
import family_print
import family_reading
import family_preview
import family_calendar
import family_child
import family_agent
import family_study
import family_settings
import family_teachers
import family_access
import family_tls
import family_task_focus
import family_wrong_questions
import family_wrong_review
import family_photo_batch
import family_diagnosis
import family_remediation
import family_agenda
import family_guided
import family_goals
import family_task_video
import family_taxonomy
import family_deeptutor
from types import SimpleNamespace
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _ThreadingHTTPServer
import ssl
import threading
from socketserver import TCPServer
from urllib.parse import urlparse, urlsplit, unquote, quote, parse_qs


class ThreadingHTTPServer(_ThreadingHTTPServer):
    # Each page opens several asset connections at once; past the stock listen queue of 5,
    # macOS resets the extra connections (ERR_CONNECTION_RESET) instead of waiting for accept.
    request_queue_size = 64
    def server_bind(self):
        TCPServer.server_bind(self)
        # Local listening does not need reverse DNS, which can block while offline.
        self.server_name, self.server_port = self.server_address[:2]


class TLSServer(ThreadingHTTPServer):
    """Home-network HTTPS listener sharing Handler; the handshake runs in the connection thread."""
    def __init__(self, address, handler, context):
        super().__init__(address, handler)
        self.context = context
    def get_request(self):
        connection, address = self.socket.accept()
        return self.context.wrap_socket(connection, server_side=True, do_handshake_on_connect=False), address
    def finish_request(self, request, client_address):
        try:
            request.settimeout(15)
            request.do_handshake()
            request.settimeout(None)
        except (OSError, ssl.SSLError):
            return  # Plain HTTP or an untrusting client; other connections keep being served.
        super().finish_request(request, client_address)


ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('FAMILY_DATA', ROOT / 'private'))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'family.sqlite3'
TOKEN = secrets.token_urlsafe(32)

# The projection endpoints are polled by every open page. A short read-through cache keyed by the database signature and
# bounded by a clock keeps a poll from recomputing the same projection while still following any committed write. It is
# read-only, in memory, per process, and never consulted by a POST.
_PROJ_CACHE = OrderedDict()
_PROJ_CACHE_LOCK = threading.Lock()
_PROJ_CACHE_MAX = 8
_PROJ_TTL = 60.0   # soft ceiling: a cache entry is served immediately; past it a background refresh runs
_PROJ_STATS = {'hits': 0, 'misses': 0, 'stale': 0, 'refreshes': 0, 'refresh_ms_last': 0.0}
_PROJ_REFRESHING = set()
_PROJ_GENERATION = 0
_PROJ_INFLIGHT = {}   # (key, serialize, generation) -> the one cold computation its concurrent readers share
_PROJ_WARMING = False   # True while the one background warmer owns the rebuild after a clear


class _ProjectionFlight:
    """One cold computation; every reader that joined it gets its payload or its error."""
    __slots__ = ('done', 'payload', 'error')

    def __init__(self):
        self.done = threading.Event()
        self.payload = None
        self.error = None


def _db_signature():
    """(path, database mtime, WAL mtime, database size): any committed write changes at least one of them."""
    try:
        st = os.stat(DB)
        db = (st.st_mtime_ns, st.st_size)
    except OSError:
        db = (0, 0)
    try:
        wal = os.stat(str(DB) + '-wal').st_mtime_ns
    except OSError:
        wal = 0
    return (str(DB), db[0], wal, db[1])


def _clear_projection_cache():
    """A write must be readable at once: drop the cached projections, so the next read rebuilds them.
    Stale-while-revalidate still covers the idle case, where only the TTL expires and no write happened.

    At most one warmer runs at a time. A clear while it runs only moves the generation on: the running warmer sees that
    before it stops and rebuilds the newest generation, so a burst of writes never starts one rebuild thread per clear."""
    global _PROJ_GENERATION, _PROJ_WARMING
    with _PROJ_CACHE_LOCK:
        _PROJ_CACHE.clear()
        _PROJ_GENERATION += 1
        if _PROJ_WARMING:
            return
        _PROJ_WARMING = True
    try:
        # Rebuild off the request path, so the very next read (which a write usually triggers) hits again.
        threading.Thread(target=_warm_state, name='projection-warmer', daemon=True).start()
    except BaseException:
        with _PROJ_CACHE_LOCK:
            _PROJ_WARMING = False
        raise


def _warm_state():
    """The one warmer: rebuild the newest generation, again whenever a clear arrived meanwhile, then stop. A failure is
    logged and not retried until the next clear. A read never waits for this thread unless it joins the same generation."""
    global _PROJ_WARMING
    built, owner = None, True
    try:
        while True:
            with _PROJ_CACHE_LOCK:
                if built == _PROJ_GENERATION:   # checked under the clear's lock: no clear can slip past unseen
                    _PROJ_WARMING = owner = False
                    return
                generation = _PROJ_GENERATION
            try:
                _cached_projection('state', None, None, snapshot, serialize=True)
            except Exception:
                traceback.print_exc()
            built = generation
    finally:
        if owner:   # an unexpected exit still frees the role, so the next clear starts a new warmer
            with _PROJ_CACHE_LOCK:
                _PROJ_WARMING = False


def _projection_stats():
    with _PROJ_CACHE_LOCK:
        stats = dict(_PROJ_STATS)
        stats['entries'] = len(_PROJ_CACHE)
        stats['refreshing'] = len(_PROJ_REFRESHING)
    total = stats['hits'] + stats['stale'] + stats['misses']
    stats['rate'] = round((stats['hits'] + stats['stale']) / total, 4) if total else 0.0
    return stats


def _store_projection(key, signature, payload, generation=None):
    """Keep a computed projection, unless a clear began after its computation did: that write owns a newer one."""
    with _PROJ_CACHE_LOCK:
        if generation is not None and generation != _PROJ_GENERATION:
            return False
        _PROJ_CACHE[key] = (time.monotonic(), payload)
        _PROJ_CACHE.move_to_end(key)
        while len(_PROJ_CACHE) > _PROJ_CACHE_MAX:
            _PROJ_CACHE.popitem(last=False)
    return True


def _refresh_projection(prefix, signature, compute, serialize, generation=None):
    """Recompute one projection off the request path; a failure keeps the previous bytes."""
    with _PROJ_CACHE_LOCK:
        if prefix in _PROJ_REFRESHING:
            return
        _PROJ_REFRESHING.add(prefix)
    started = time.monotonic()
    try:
        result = compute()
        payload = json.dumps(result, ensure_ascii=False).encode() if serialize else copy.deepcopy(result)
        # A write that raced this refresh owns the newer projection: do not store this older one.
        if _db_signature() == signature and _store_projection((*prefix, signature), signature, payload, generation):
            with _PROJ_CACHE_LOCK:
                _PROJ_STATS['refreshes'] += 1
                _PROJ_STATS['refresh_ms_last'] = round((time.monotonic() - started) * 1000, 1)
    except Exception:
        traceback.print_exc()
    finally:
        with _PROJ_CACHE_LOCK:
            _PROJ_REFRESHING.discard(prefix)


def _cached_projection(kind, child, day, compute, serialize=False):
    """Stale-while-revalidate cache for one projection.

    A read never waits for a rebuild: the newest bytes for this projection are returned at once, and when they are older
    than _PROJ_TTL (or the database changed under them) one background refresh is started for the current database
    signature. Only a read with no bytes at all for this projection computes synchronously. With serialize=True the value
    is the exact response body bytes; otherwise a deep copy is returned so a caller cannot change what the next hit sees.

    Concurrent reads with no bytes for the same key share one computation: the first computes, the others wait for its
    payload (or its error) and each gets its own copy. A clear starts a new generation, so a read after it never joins a
    computation that began before it, and that older computation is not stored over the newer one."""
    child, day = child or '', day or ''
    signature = _db_signature()
    prefix = (kind, child, day, str(DB))
    key = (*prefix, signature)
    stale = None
    with _PROJ_CACHE_LOCK:
        current = _PROJ_CACHE.get(key)
        if current is not None:
            _PROJ_CACHE.move_to_end(key)
            if time.monotonic() - current[0] <= _PROJ_TTL:
                _PROJ_STATS['hits'] += 1
                value = current[1]
                return value if serialize else copy.deepcopy(value)
        for older in reversed(_PROJ_CACHE):
            if older[:4] == prefix:
                stale = _PROJ_CACHE[older][1]
                break
        generation = _PROJ_GENERATION
        if stale is None:
            _PROJ_STATS['misses'] += 1
            flight_key = (*key, serialize, generation)
            flight = _PROJ_INFLIGHT.get(flight_key)
            owner = flight is None
            if owner:
                flight = _PROJ_INFLIGHT[flight_key] = _ProjectionFlight()
    if stale is not None:
        _PROJ_STATS['stale'] += 1
        threading.Thread(target=_refresh_projection, args=(prefix, signature, compute, serialize, generation),
                         daemon=True).start()
        return stale if serialize else copy.deepcopy(stale)
    if not owner:
        flight.done.wait()
        if flight.error is not None:
            raise flight.error
        return flight.payload if serialize else copy.deepcopy(flight.payload)
    try:
        result = compute()
        payload = json.dumps(result, ensure_ascii=False).encode() if serialize else copy.deepcopy(result)
        if _db_signature() == signature:
            _store_projection(key, signature, payload, generation)
        flight.payload = payload
    except BaseException as error:
        flight.error = error
        raise
    finally:
        # Stored first, then released: a later read finds either this flight or the stored bytes, never neither.
        with _PROJ_CACHE_LOCK:
            if _PROJ_INFLIGHT.get(flight_key) is flight:
                del _PROJ_INFLIGHT[flight_key]
        flight.done.set()
    return payload if serialize else result


CA_ROUTE = '/family-ca.crt'
CATEGORIES = ['学习进展', '课程进度', '成绩', '兴趣', '情绪', '家长观察']
MAX_UPLOAD = 20 * 1024 * 1024
ASSISTANCE = ('', '独立尝试', '少量提示', '逐步帮助', '看过讲解或答案')
PRACTICE_RELATIONS = ('', '同一道题或同一片段', '相近的新题或新片段', '范围或难度不同')
CARE_CHOICES = ('', '愿意试试', '暂不考虑', '改天回看')
TRANSCRIPT_STATES = ('', '待核对', '已核对')
TASK_CHECK_NOTE = '家长通过清单勾选确认此事项已完成。'
TASK_DISMISSED = ('不参加', '不适用')
TASK_CLOSED = ('已完成', *TASK_DISMISSED, '已归档')
TASK_STATUSES = ('待跟进', '进行中', '已完成', *TASK_DISMISSED)
BUNDLE = ('app.js', 'reading.js', 'calendar.js', 'child-access.js', 'learning.js', 'study.js', 'homework-input.js', 'settings.js', 'guided.js', 'teachers.js', 'goals.js', 'wrong-review.js', 'topic-diagnosis.js')
STATIC = {'/': 'index.html', '/wechat-adapter.js': 'wechat/h5/wechat-adapter.js', '/wechat-adapter.css': 'wechat/h5/wechat-adapter.css', **{'/'+name: name for name in (
    *BUNDLE, 'startup.js', 'ui.css', 'learning.css', 'study.css', 'homework-input.css', 'teachers.css', 'wrong-review.css', 'workbench.css', 'growth-world.js',
    'vendor/three.module.min.js', 'vendor/three.core.min.js', 'vendor/wrong-notebook/image-crop.js')}}


@lru_cache(maxsize=32)
def static_asset(files, versions):
    body = b'\n;\n'.join(p.read_bytes() for p in files)
    if len(files) > 1:
        body = b'(()=>{\n' + body + b'\n})();\n'
    return body, gzip.compress(body, mtime=0), 'W/"'+hashlib.sha256(body).hexdigest()+'"'


def asset(files):
    files = tuple(files)
    versions = tuple((s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for s in (p.stat() for p in files))
    return static_asset(files, versions)


def prepare_assets():
    # Fixed pages contain no family data. Prepare once; file changes rebuild on access.
    groups = [(ROOT/name,) for name in (*STATIC.values(), 'child.html', 'child.js', 'child.css')]
    for files in [*groups, tuple(ROOT/name for name in BUNDLE)]:
        if all(p.is_file() for p in files):
            asset(files)


def accepts_gzip(value):
    accepted = {}
    for item in value.lower().split(','):
        coding, *params = item.strip().split(';')
        quality = 1.0
        for param in params:
            key, _, val = param.strip().partition('=')
            if key == 'q':
                try: quality = float(val)
                except ValueError: quality = 0
        accepted[coding.strip()] = 0 < quality <= 1
    return accepted.get('gzip', accepted.get('*', False))

class _CachedConnection(sqlite3.Connection):
    """A connection that may remember the profile tables it already read in this request."""
    pass

class ProfileError(ValueError):
    def __init__(self,message,status=400,code='invalid_profile'):
        super().__init__(message);self.status=status;self.code=code

class TaskError(ValueError):
    def __init__(self,message,status=400,code='invalid_task'):
        super().__init__(message);self.status=status;self.code=code

class RecordError(ValueError):
    def __init__(self,message,status=400,code='invalid_record'):
        super().__init__(message);self.status=status;self.code=code
        self.not_saved=False;self.request_known=False

def connect():
    # Every writer of this file shares family_llm.durable_sqlite: WAL only on a SQLite with the WAL-reset fix, checked on each
    # connection (no per-path cache: another process switching or replacing the file is always seen), synchronous=FULL on each.
    c = family_llm.durable_sqlite(sqlite3.connect(DB, factory=_CachedConnection), enter_wal=True)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS records (id INTEGER PRIMARY KEY, child TEXT, day TEXT, category TEXT, subject TEXT, title TEXT, note TEXT, source TEXT, score REAL, total REAL, created TEXT, attachments TEXT NOT NULL DEFAULT '[]', related_record_id INTEGER, followup_kind TEXT NOT NULL DEFAULT '')")
    for name, declaration in [('attachments', "TEXT NOT NULL DEFAULT '[]'"), ('related_record_id', 'INTEGER'), ('followup_kind', "TEXT NOT NULL DEFAULT ''"), ('assistance', "TEXT NOT NULL DEFAULT ''"), ('practice_relation', "TEXT NOT NULL DEFAULT ''"), ('comparison_note', "TEXT NOT NULL DEFAULT ''"), ('care_choice', "TEXT NOT NULL DEFAULT ''"), ('care_review_on', "TEXT NOT NULL DEFAULT ''"), ('request_key', "TEXT NOT NULL DEFAULT ''"), ('request_hash', "TEXT NOT NULL DEFAULT ''"), ('transcript', "TEXT NOT NULL DEFAULT ''"), ('transcript_state', "TEXT NOT NULL DEFAULT ''"), ('linked_task_id', "TEXT NOT NULL DEFAULT ''"), ('linked_task_at', "TEXT NOT NULL DEFAULT ''")]:
        if name not in [r['name'] for r in c.execute('PRAGMA table_info(records)')]:
            try: c.execute('ALTER TABLE records ADD COLUMN '+name+' '+declaration)
            except sqlite3.OperationalError:
                if name not in [r['name'] for r in c.execute('PRAGMA table_info(records)')]:
                    c.close(); raise
    if 'review_output_ids' not in [r['name'] for r in c.execute('PRAGMA table_info(records)')]:
        try: c.execute('ALTER TABLE records ADD COLUMN review_output_ids TEXT')
        except sqlite3.OperationalError:
            if 'review_output_ids' not in [r['name'] for r in c.execute('PRAGMA table_info(records)')]:
                c.close(); raise
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS record_request_key ON records(request_key) WHERE request_key<>''")
    c.execute("CREATE INDEX IF NOT EXISTS records_child_day_idx ON records(child,day DESC,id DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS records_source_idx ON records(source)")
    c.execute("CREATE INDEX IF NOT EXISTS records_linked_task_idx ON records(linked_task_id)")
    c.execute('CREATE TABLE IF NOT EXISTS uploads (id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL, mime TEXT NOT NULL, created TEXT NOT NULL)')
    # The client's own upload request key (optional; old uploads have none): a retry after a lost receipt reads the same original back.
    if 'request_key' not in [r['name'] for r in c.execute('PRAGMA table_info(uploads)')]:
        try: c.execute('ALTER TABLE uploads ADD COLUMN request_key TEXT')
        except sqlite3.OperationalError:
            if 'request_key' not in [r['name'] for r in c.execute('PRAGMA table_info(uploads)')]:
                c.close(); raise
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS upload_request_key ON uploads(request_key) WHERE request_key IS NOT NULL')
    c.execute('CREATE TABLE IF NOT EXISTS revisions (id INTEGER PRIMARY KEY, record_id INTEGER, previous TEXT, changed TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS task_updates (id TEXT PRIMARY KEY, status TEXT, note TEXT, updated TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS task_history (id INTEGER PRIMARY KEY, task_id TEXT, status TEXT, note TEXT, updated TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS manual_tasks (id TEXT PRIMARY KEY, child TEXT NOT NULL, title TEXT NOT NULL, due TEXT NOT NULL, original_status TEXT NOT NULL, source TEXT NOT NULL, action TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS record_task_creations (task_id TEXT PRIMARY KEY, record_id INTEGER NOT NULL, request_hash TEXT NOT NULL, linked_at TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS profile_overrides (child_id TEXT PRIMARY KEY, name TEXT NOT NULL, grade TEXT NOT NULL, classroom TEXT NOT NULL, version INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS profile_aliases (alias TEXT PRIMARY KEY, child_id TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS profile_history (child_id TEXT NOT NULL, version INTEGER NOT NULL, previous TEXT NOT NULL, current TEXT NOT NULL, reason TEXT NOT NULL, changed TEXT NOT NULL, PRIMARY KEY(child_id,version))')
    return c

@lru_cache(maxsize=64)
def _read_cached(path, mtime_ns, size):
    # Same file bytes, same answer: the signature is what invalidates it, never a clock.
    return Path(path).read_text()

def read(name):
    p = ROOT / name
    try:
        st = p.stat()
    except OSError:
        return ''
    return _read_cached(str(p), st.st_mtime_ns, st.st_size)

def profile_state(connection=None):
    if connection is None:
        with connect() as c: return profile_state(c)
    cached = getattr(connection, '_profile_cache', None)
    if cached is not None and cached[0] == connection.total_changes:
        return cached[1]
    rows = []
    for line in read('家庭运行规则.md').splitlines():
        cells = [x.strip() for x in line.strip('|').split('|')]
        if len(cells) == 5 and cells[0].startswith('child-'):
            rows.append(dict(id=cells[0], name=cells[1].split('（')[0], label=cells[1], age=cells[3], grade=cells[4]))
    if len({p['id'] for p in rows})!=len(rows) or len({p['name'] for p in rows})!=len(rows):
        raise ProfileError('孩子档案标识或称呼重复，请先核对家庭配置',409,'profile_conflict')
    owners={r['alias']:r['child_id'] for r in connection.execute('SELECT * FROM profile_aliases')}
    overrides={r['child_id']:dict(r) for r in connection.execute('SELECT * FROM profile_overrides')}
    known={p['id'] for p in rows}
    for ident,row in overrides.items():
        if ident not in known:
            rows.append(dict(id=ident,name=row['name'],label=row['name'],age='未填写',grade=row['grade']))
    def reserve(name,ident):
        if name in owners and owners[name]!=ident:
            raise ProfileError('孩子称呼与历史归属冲突，请先核对家庭配置',409,'profile_conflict')
        owners[name]=ident
    for p in rows:
        reserve(p['name'],p['id'])
        suffix=p['label'][len(p['name']):]
        p.update(classroom='',version=0,history=[])
        if p['id'] in overrides:
            row=overrides[p['id']]
            p.update({k:row[k] for k in ['name','grade','classroom','version']})
        reserve(p['name'],p['id']);p['label']=p['name']+suffix
        p['history']=[dict(version=r['version'],previous=json.loads(r['previous']),current=json.loads(r['current']),reason=r['reason'],changed=r['changed'])
                      for r in connection.execute('SELECT * FROM profile_history WHERE child_id=? ORDER BY version DESC',(p['id'],))]
    result = (rows, owners)
    try:
        connection._profile_cache = (connection.total_changes, result)
    except AttributeError:
        pass
    return result

def profiles(connection=None):
    return profile_state(connection)[0]

def child_names(connection=None):
    children,owners=profile_state(connection);names={p['id']:p['name'] for p in children}
    return {alias:names[ident] for alias,ident in owners.items() if ident in names}

def save_profile(obj):
    ident=clean(obj,'child_id',100);name=clean(obj,'name',80)
    grade=clean(obj,'grade',80);classroom=clean(obj,'classroom',80);reason=clean(obj,'reason',1000)
    if not name or not reason: raise ProfileError('请填写孩子称呼和更正依据')
    for value in [name,grade,classroom]:
        if '|' in value or any(ord(c)<32 or ord(c)==127 for c in value): raise ProfileError('档案字段不能含竖线、换行或控制字符')
    if '（' in name or '）' in name: raise ProfileError('称呼不加全角括号备注')
    version=obj.get('version')
    if type(version) is not int or not 0<=version<2147483647: raise ProfileError('档案版本不正确，请刷新后重试')
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        children,owners=profile_state(c);profile=next((p for p in children if p['id']==ident),None)
        if profile is None: raise ProfileError('孩子档案不存在',404,'profile_not_found')
        if profile['version']!=version: raise ProfileError('档案已更新，请刷新后核对再保存',409,'profile_version_conflict')
        if name in owners and owners[name]!=ident: raise ProfileError('该称呼已属于另一位孩子，历史称呼也不能重新分配',409,'profile_alias_conflict')
        if name not in owners and (c.execute('SELECT 1 FROM records WHERE child=?',(name,)).fetchone() or c.execute('SELECT 1 FROM manual_tasks WHERE child=?',(name,)).fetchone()):
            raise ProfileError('该称呼已有归属未核对的记录，请先核对',409,'profile_alias_conflict')
        if name not in owners:
            unclaimed={t['child'] for t in tasks(c)}
            try:
                for filename in ['陪伴建议.json','采集状态.json']:
                    path=DATA/filename
                    if not path.exists(): continue
                    sources=json.loads(path.read_text())
                    if not isinstance(sources,(list,dict)): raise ValueError()
                    for source in sources if isinstance(sources,list) else sources.values():
                        if isinstance(source,dict) and isinstance(source.get('child'),str): unclaimed.add(source['child'])
            except (OSError,ValueError):
                raise ProfileError('来源归属暂时无法核对，请修复后再更正称呼',409,'profile_source_error') from None
            if name in unclaimed: raise ProfileError('该称呼已有归属未核对的来源，请先核对',409,'profile_alias_conflict')
        previous={k:profile[k] for k in ['name','grade','classroom']}
        current=dict(name=name,grade=grade,classroom=classroom)
        if previous==current: return profile
        # Reserve all existing names, not only the changed child's name. Historical
        # ownership survives later renames and is never assigned to another child.
        for alias,owner in owners.items(): c.execute('INSERT OR IGNORE INTO profile_aliases VALUES (?,?)',(alias,owner))
        c.execute('INSERT OR IGNORE INTO profile_aliases VALUES (?,?)',(name,ident))
        c.execute('INSERT INTO profile_overrides VALUES (?,?,?,?,?) ON CONFLICT(child_id) DO UPDATE SET name=excluded.name,grade=excluded.grade,classroom=excluded.classroom,version=excluded.version',
                  (ident,name,grade,classroom,version+1))
        c.execute('INSERT INTO profile_history VALUES (?,?,?,?,?,?)',(ident,version+1,json.dumps(previous,ensure_ascii=False),json.dumps(current,ensure_ascii=False),reason,dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat()))
        for alias,owner in owners.items():
            if owner==ident:
                c.execute('UPDATE records SET child=? WHERE child=?',(name,alias))
                c.execute('UPDATE manual_tasks SET child=? WHERE child=?',(name,alias))
        try:
            del c._profile_cache
        except AttributeError:
            pass
        return next(p for p in profiles(c) if p['id']==ident)

def tasks(connection=None):
    if connection is None:
        with connect() as c: return tasks(c)
    names=child_names(connection)
    result = []
    for line in read('跟踪台账.md').splitlines():
        cells = [x.strip() for x in line.strip('|').split('|')]
        if len(cells) == 7 and re.fullmatch(r'[A-Z]+\d+', cells[0]):
            result.append(dict(zip(['id','child','title','due','original_status','source','action'], cells)))
    manual=[dict(r) for r in connection.execute('SELECT * FROM manual_tasks ORDER BY rowid DESC')]
    # A family- or child-recorded item without its own goal reads its saved words (study report.text, the full original) as its
    # action, display only: a goal stays first, school tasks never take these words, and nothing is saved or rewritten.
    recorded=(family_study.FAMILY_CAPTURE,family_study.CHILD_REPORT_PENDING,family_study.CHILD_REPORT_CONFIRMED)
    if any(not str(t.get('action') or '').strip() and t['source'] in recorded for t in manual) and \
            'report' in {r[1] for r in connection.execute('PRAGMA table_info(study_items)')}:
        words={}
        for row in connection.execute("SELECT task_id,report FROM study_items WHERE report IS NOT NULL AND report<>''"):
            try: text=str(json.loads(row['report']).get('text') or '').strip()
            except (ValueError,TypeError,AttributeError): continue
            if text: words.setdefault(row['task_id'],text)
        for t in manual:
            # Words that are only the title itself add nothing and would repeat it: such an item keeps no action lines.
            if not str(t.get('action') or '').strip() and t['source'] in recorded and words.get(t['id']) not in (None,str(t.get('title') or '').strip()):
                t['action']=words[t['id']]
    focuses=family_task_focus.read_all(connection)
    updates={r['id']:dict(r) for r in connection.execute('SELECT id,status,updated FROM task_updates')}
    all_tasks=manual+result
    origins=list({t['source'].splitlines()[0].removeprefix('Agent建议:') for t in all_tasks if t['source'].startswith('Agent建议:')})
    proposals={}
    if origins and connection.execute("SELECT 1 FROM sqlite_master WHERE name='agent_items'").fetchone():
        for i in range(0,len(origins),500):
            chunk=origins[i:i+500]
            for row in connection.execute('SELECT * FROM agent_items WHERE id IN ('+','.join('?'*len(chunk))+')',chunk):
                proposals[row['id']]=row
    for task in all_tasks:
        task['child']=names.get(task['child'],task['child'])
        task['focus']=focuses.get(task['id'],family_task_focus.default())
        if task['source'].startswith('Agent建议:'):
            origin=task['source'].splitlines()[0].removeprefix('Agent建议:')
            proposal=proposals.get(origin)
            if proposal:
                plan_data=json.loads(proposal['plan'])
                task['advice']=plan_data.get('school_task',{}).get('advice','')
                task['school_origin']=proposal['kind']=='school' and proposal['state']=='accepted' and proposal['task_id']==task['id']
                same=plan_data.get('school_same_task')
                # A verified same-affair relation of this saved task (family_agent._reconcile_school_same): display grouping only.
                if task['school_origin'] and isinstance(same,dict) and same.get('task_id'): task['school_same_as']=str(same['task_id'])
                changes=plan_data.get('school_changes',[]);last=changes[-1] if changes else {};update=updates.get(task['id'],{})
                task['school_completion_needs_review']=bool(task['school_origin'] and last.get('change') in ('update','append') and update.get('status')=='已完成' and update.get('updated','')<last.get('confirmed_at',''))
                if task['school_origin']:
                    # An earlier release's saved words read by the current sibling guard: display only, the saved task stays.
                    title,action=family_agent.school_saved_own_words(connection,proposal,task['title'],task['action'])
                    if not task['focus']['title']: task['title']=title
                    if not task['focus']['goal']: task['action']=action
        if task['focus']['title']: task['original_title']=task['title'];task['title']=task['focus']['title']
        if task['focus']['goal']: task['original_action']=task['action'];task['action']=task['focus']['goal']
    profile_ids={p['name']:p['id'] for p in profiles(connection)}
    progress_by_task=task_progress_map(connection,all_tasks,names,profile_ids)
    for task in all_tasks:
        progress=progress_by_task.get(task['id'])
        if progress: task['progress']=progress
    return family_agenda.enrich(SimpleNamespace(**globals()),connection,all_tasks)

def care_notes(connection=None):
    p=DATA/'陪伴建议.json'
    if not p.exists(): return dict(items=[],error='')
    if connection is None:
        with connect() as c: return care_notes(c)
    try:
        items=json.loads(p.read_text())
        if not isinstance(items,list) or len(items)>20: raise ValueError()
        seen=set();names=child_names(connection);original_dates={}
        for item in items:
            for key in ['id','child','topic','title','evidence','action','review_on','expires_on']:
                if not isinstance(item.get(key),str) or not item[key].strip() or len(item[key])>2000: raise ValueError()
            if len(item['id'])>60 or len(item['title'])>120 or item['id'] in seen: raise ValueError()
            if item['child'] not in names: raise ValueError()
            item['child']=names[item['child']]
            seen.add(item['id'])
            dt.date.fromisoformat(item['review_on']);dt.date.fromisoformat(item['expires_on'])
            original_dates[item['id']]=item['review_on']
            item.update(review_status='',care_choice='',care_review_on='',choice_record_id=None,review_state_source='none')
    except (OSError,ValueError,TypeError,AttributeError):
        return dict(items=[],error='陪伴建议读取失败，其他记录仍可使用。')
    error='';state_path=DATA/'陪伴提醒状态.json'
    state_error='陪伴提醒状态暂时无法核对，仍保留已有建议；请核对是否停推或延期。'
    try:
        states=json.loads(state_path.read_text()) if state_path.exists() else {}
        if not isinstance(states,dict): raise ValueError()
        for item in items:
            if item['id'] not in states: continue
            state=states[item['id']]
            if not isinstance(state,dict) or state.get('status') not in ['awaiting_parent_feedback','declined','deferred']:
                error=state_error;continue
            status=state['status']
            if status=='deferred':
                date=state.get('next_review_on')
                try:
                    if not isinstance(date,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',date): raise ValueError()
                    dt.date.fromisoformat(date)
                except ValueError:
                    error=state_error;continue
                item['review_on']=date
            item['review_status']=status
            item['review_state_source']='legacy_json'
    except (OSError,ValueError,TypeError):
        error=state_error
    columns={row['name'] for row in connection.execute('PRAGMA table_info(records)')}
    if {'care_choice','care_review_on'} <= columns:
        by_id={item['id']:item for item in items}
        for row in connection.execute("SELECT id,child,source,care_choice,care_review_on FROM records WHERE care_choice<>'' ORDER BY id"):
            source=row['source']
            if not isinstance(source,str) or not source.startswith('陪伴建议:'): continue
            item=by_id.get(source[len('陪伴建议:'):])
            if item is None: continue
            choice,date=row['care_choice'],row['care_review_on']
            try:
                if names.get(row['child'])!=item['child'] or choice not in CARE_CHOICES[1:]: raise ValueError()
                if choice=='改天回看':
                    if not isinstance(date,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',date): raise ValueError()
                    dt.date.fromisoformat(date)
                elif date!='': raise ValueError()
            except (ValueError,TypeError):
                error='陪伴建议的明确选择记录暂时无法核对，请检查孩子归属和回看日期。';continue
            item.update(care_choice=choice,care_review_on=date,choice_record_id=row['id'],review_state_source='record',
                        review_status={'愿意试试':'accepted','暂不考虑':'declined','改天回看':'deferred'}[choice])
            if choice=='改天回看': item['review_on']=date
            else:
                # A later choice resets a prior deferral to the original proposal date.
                item['review_on']=original_dates[item['id']]
    elif {'care_choice','care_review_on'} & columns:
        error='陪伴建议选择字段不完整，请检查应用升级状态。'
    return dict(items=items,error=error)

def snapshot():
    with connect() as c:
        c.execute('BEGIN')
        children=profiles(c);names=child_names(c);ts=tasks(c);care=care_notes(c)
        records = [dict(r) for r in c.execute('SELECT * FROM records ORDER BY day DESC,id DESC')]
        for r in records: r['attachments'] = json.loads(r['attachments'])
        family_wrong_review.read_regions(SimpleNamespace(**globals()),c,records,names)
        family_photo_batch.read_regions(SimpleNamespace(**globals()),c,records,names)
        attach_retry_views(c,records,children)
        family_taxonomy.mark_followup_basis(c,records)  # 与学习进展同一读法：识别更正改了题面/原答之前的订正/复测只作历史
        uploads = [upload_info(r) for r in c.execute('SELECT * FROM uploads ORDER BY created DESC,id DESC')]
        updates = {r['id']:dict(r) for r in c.execute('SELECT * FROM task_updates')}
        report_meta={}
        if 'report' in {r[1] for r in c.execute('PRAGMA table_info(study_items)')}:
            for row in c.execute("SELECT task_id,day,report FROM study_items WHERE report<>'{}'"):
                report=json.loads(row['report']);report_meta[row['task_id']]=dict(day=row['day'],needs_review=report.get('actor')=='child' and not report.get('confirmed_at'))
        history = {}
        for r in c.execute('SELECT * FROM task_history ORDER BY id DESC'):
            history.setdefault(r['task_id'], []).append(dict(r))
    for t in ts:
        t['update'] = updates.get(t['id'])
        t['history'] = history.get(t['id'], [])
        if t['id'] in report_meta: t['homework_report']=report_meta[t['id']]
    p = DATA / '采集状态.json'
    sync_error=''
    try:
        sync=json.loads(p.read_text()) if p.exists() else {}
        if not isinstance(sync,dict): raise ValueError('invalid collection state')
    except (OSError,ValueError):
        sync={}
        sync_error='消息采集状态暂时无法读取；已有家庭记录仍可查看、手动录入和跟进。'
    for source in sync.values():
        if isinstance(source,dict) and isinstance(source.get('child'),str): source['child']=names.get(source['child'],source['child'])
    attachments = [p.name for p in (DATA/'attachments').glob('*') if p.is_file() and not p.is_symlink()]
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    try:
        today_calendar=calendar_snapshot(today,today)
    except (OSError,sqlite3.Error,ValueError,TypeError,RecursionError):
        today_calendar=dict(events=[],timetables=[],source_error='今日日历暂时无法读取，请到日历重试；不能据此判断今天没有安排。')
        # The list does not hang on the calendar: one calendar row that cannot be verified leaves only the plans out.
        try: today_calendar.update(family_agenda.snapshot(SimpleNamespace(**globals()),today,today))
        except (OSError,sqlite3.Error,ValueError,TypeError,RecursionError): pass
    try:
        # The shared projection this same read just ran for the day list (its 'inbox' present): its verdicts, not a second run.
        agent=agent_store().snapshot(proofs=dict(today_calendar.get('historical') or {}) if 'inbox' in today_calendar else None)
    except (OSError,sqlite3.Error,ValueError,TypeError):
        agent=dict(enabled=False,state='error',last_error='成长助手状态暂时无法读取，已有记录仍可使用。',items=[],sources=[])
    printing=printer_config();printing['jobs']=print_store().list_jobs()
    # The home list of each child reads the same server projection as the Mac workbench; a failure leaves the page's own reading.
    today_view={}
    if isinstance(today_calendar.get('inbox'),list):
        try:
            week=week_days(today);cal,schedule_error=schedule_read(week[0],week[-1])
            with connect() as c:
                c.execute('BEGIN')
                learning={p['id']:learning_view(c,p,ts,today) for p in children}
                mot_states={p['id']:family_motivation.read_state(c,p['id'],today) for p in children}
            today_view={p['id']:day_projection(today_calendar['inbox'],cal,schedule_error,ts,records,p,today,today,learning[p['id']],mot_states[p['id']]) for p in children}
        except (KeyError,TypeError,ValueError,AttributeError,OSError,sqlite3.Error): today_view={}
    return dict(today_view=today_view,asr=dict(configured=bool(os.environ.get('FAMILY_ASR_URL'))),llm=dict(configured=settings_store().model_state()['configured']),children=children, tasks=ts, records=records, sync=sync, sync_error=sync_error, attachments=attachments, uploads=uploads, care=care,
                growth=read('学习与成长.md'), sources=read('消息来源.md'), token=TOKEN, record_categories=CATEGORIES,
                rewards=family_growth.summarize(children,records,ts,today),reading=family_reading.Store(connect,lambda:children,lambda:ts).snapshot(),printing=printing,today=today,today_calendar=today_calendar,agent=agent)

def day_view(child_id,day):
    """GET /api/day: one child's one day for any client, read only (no collection, model call, table or write). Any exact date
    is navigable, as the calendar's history is; the same request gives that day's lessons and plans, the Monday-Sunday counts
    by the same day rule (one read, the rule run in memory) and the child's learning evidence (day_projection)."""
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    day=day or today
    if not family_agenda.exact_day(day):
        raise TaskError('请选择一个有效日期',400,'day_invalid')
    with connect() as c:
        c.execute('BEGIN')
        children=profiles(c)
        child=next((p for p in children if p['id']==child_id),None) if child_id else (children[0] if children else None)
        if child_id and child is None: raise TaskError('这个孩子的档案不存在，请刷新后重新选择',404,'child_missing')
        ts=tasks(c) if child else []
        records=[dict(r) for r in c.execute('SELECT * FROM records WHERE child=? ORDER BY day DESC,id DESC',(child['name'],))] if child else []
        if records:
            attach_retry_views(c,records,[child])
            family_taxonomy.mark_followup_basis(c,records)  # 与 /api/state、学习进展同一读法：更正原题/原答之前的订正/复测只作历史
            # 与 /api/state 同一只读范围守卫：同孩子/原件字节/原依据仍成立才是 current，否则只作历史。
            family_wrong_review.read_regions(SimpleNamespace(**globals()),c,records,child_names(c))
        learning=learning_view(c,child,ts,today) if child else None
        mot_state=family_motivation.read_state(c,child['id'],today) if child else None
    for r in records: r['attachments']=json.loads(r['attachments'])
    listed=[dict(id=p['id'],name=p['name']) for p in children]
    if child is None: return dict(today=today,day=day,child_id='',children=listed,token=TOKEN,groups=[],closed=[],wrong=[],counts=dict(open=0,closed=0))
    week=week_days(day)
    cal,schedule_error=schedule_read(week[0],week[-1])
    inbox=family_agenda.snapshot(SimpleNamespace(**globals()),week[0],week[-1])['inbox']
    view=day_projection(inbox,cal,schedule_error,ts,records,child,day,today,learning,mot_state)
    coverage=school_coverage(child['id'])
    return dict(today=today,day=day,child_id=child['id'],child_name=child['name'],children=listed,token=TOKEN,source_error=(cal or {}).get('source_error',''),**view,
                **(dict(school_unknown=True) if coverage is None else coverage))

SCHOOL_READ_OK='最近读取成功'

def school_read_status(source,agent,now):
    """One source's read status by the web list's own rule (app.js currentSourceStatus), on the server clock: a future or
    unparseable receipt and an overdue next read stay 读取待核对; a recent successful read with nothing new is success."""
    if not source.get('enabled'): return '已停用'
    if agent.get('enabled') is False: return '采集已暂停'
    if source.get('error'): return '最近读取未成功'
    if not source.get('last_success'): return '尚未读取'
    def moment(value):
        try: t=dt.datetime.fromisoformat(str(value))
        except (ValueError,TypeError): return None
        return t if t.tzinfo else t.astimezone()
    time,due=moment(source['last_success']),moment(source.get('next_collection_at'))
    if time is None or time>now+dt.timedelta(seconds=60): return '读取待核对'
    interval=agent.get('collection_interval_minutes')
    overdue=now>due+dt.timedelta(minutes=5) if due else now-time>dt.timedelta(minutes=interval+5 if interval in (30,60) else 15)
    return '读取待核对' if overdue else SCHOOL_READ_OK

def school_coverage(child_id,now=None):
    """This child's school-message coverage for the Mac list, read only through agent_store(read_only=True) and the web
    list's own rules: messages received but not yet organized (school_pending) and each own source whose read status is
    not 最近读取成功 (school_read_gaps). Agent tables never created read the configured sources as never read, creating
    nothing; no configured source has nothing to report. None when it cannot be checked, never a guess; nothing is
    collected, organized, retried or written."""
    now=now or dt.datetime.now().astimezone()
    try: agent=agent_store(read_only=True).snapshot()
    except sqlite3.OperationalError as error:
        if 'no such table' not in str(error): return None
        try: config=json.loads((DATA/'agent.json').read_text())
        except FileNotFoundError: return dict(school_pending=0,school_read_gaps=[])
        except (OSError,ValueError): return None
        if not isinstance(config,dict) or not isinstance(config.get('sources',[]),list): return None
        agent=dict(enabled=config.get('enabled'),sources=[dict(s,last_success='',error='',pending_message_count=0) for s in config.get('sources',[]) if isinstance(s,dict)])
    except Exception: return None
    try:
        mine=[s for s in agent['sources'] if s.get('child_id')==child_id]
        pending=sum(s['pending_message_count'] for s in mine if type(s.get('pending_message_count')) is int and s['pending_message_count']>0)
        # A source whose messages ran out of automatic attempts carries the same line in its error; hand it over verbatim
        # as an optional reason, leaving name/status and the gap filter untouched.
        gaps=[dict(name=str(s.get('name') or '学校消息来源'),status=status,
                   **({'reason':str(s['error'])} if str(s.get('error') or '').startswith(family_agent.SCHOOL_READ_GAP_PREFIX) else {}))
              for s in mine for status in [school_read_status(s,agent,now)] if status!=SCHOOL_READ_OK]
    except (KeyError,TypeError,AttributeError): return None
    return dict(school_pending=pending,school_read_gaps=gaps)

def week_days(day):
    first=dt.date.fromisoformat(day);first-=dt.timedelta(days=first.weekday())
    return [(first+dt.timedelta(days=n)).isoformat() for n in range(7)]

SCHEDULE_ERROR='课表和日程暂时读不到，不能据此判断这天没课或没有安排；事项清单不受影响。'

def schedule_read(start,end):
    """The calendar's own expanded lessons and plans (family_calendar.Store.snapshot: repeats, per-date changes, extra times,
    timetable dates), read without creating a table. A failure is only the schedule's own error, never the list's."""
    try: return review_basis(family_calendar.Store(connect,profiles,DATA,initialize=False).snapshot(start,end)),''
    except (family_calendar.CalendarError,OSError,sqlite3.Error,ValueError,TypeError,KeyError,RecursionError): return None,SCHEDULE_ERROR

def review_basis(cal):
    """Each family review read against its wrong record as it is now: current, basis_changed (the record was corrected
    after the parent approved the review) or missing. Read only; the saved link is shown, never relinked."""
    reviews=[e for e in cal['events'] if e.get('review')]
    if not reviews: return cal
    import family_taxonomy
    c=connect()
    try:
        names={p['id']:p['name'] for p in profiles(c)}
        for e in reviews:
            r=e['review'];row=c.execute('SELECT id,child,day,subject,title,note,source,attachments,created FROM records WHERE id=?',(r['record_id'],)).fetchone()
            ok=row is not None and row['child']==names.get(r['child_id']) and family_taxonomy.WRONG_SOURCE in (row['source'] or '')
            e['review']=dict(r,basis_state='missing' if not ok else 'current' if record_basis_hash(row,r['child_id'])==r['basis'] else 'basis_changed',
                             record_title=(row['title'] or '') if ok else '')
    finally: c.close()
    return cal

def calendar_review_check(c,review):
    """A new family review's link checked together inside the calendar save: the raw child, the original wrong record (the
    topic panel's own reader), its present basis, the parent's current confirmed topic or none, and the record's own
    original task ('' for a standalone wrong record, never invented). Same titles are no identity. Reads only."""
    import family_taxonomy
    try: record=family_taxonomy.wrong_record(SimpleNamespace(**globals()),c,review['child_id'],review['record_id'])
    except family_taxonomy.TaxonomyError as e: raise family_calendar.CalendarError(str(e),e.status,'review_'+e.code) from None
    if family_taxonomy.record_hash(record)!=review['basis']:
        raise family_calendar.CalendarError('原错题已更正，这次复习安排的依据已变；请重新打开原错题核对后再安排',409,'review_basis_changed')
    task=c.execute('SELECT linked_task_id FROM records WHERE id=?',(review['record_id'],)).fetchone()[0] or ''
    if review['task_id']!=task: raise family_calendar.CalendarError('原作业和这道错题保存的不一致，请重新打开原错题',409,'review_task_mismatch')
    if review['topic_id']:
        current=[l for l in family_taxonomy.links(c,review['child_id'],record) if l['basis']=='current']
        if not current or current[-1]['state']!='confirmed' or current[-1]['topic_id']!=review['topic_id']:
            raise family_calendar.CalendarError('这个知识点还没有在这道错题上确认',409,'review_topic_not_confirmed')

def record_review_context(c,record):
    """For the topic panel, read only: the record's own original task (explicit link, same child), the family reviews saved
    for this record of this child (date, status, approved basis current or history) and the parent-kept topic hint."""
    import family_taxonomy,family_diagnosis
    row=dict(c.execute('SELECT * FROM records WHERE id=?',(record['id'],)).fetchone())
    task=None
    if row.get('linked_task_id'):
        try: t=next((t for t in tasks(c) if t.get('id')==row['linked_task_id']),None)
        except (OSError,ValueError,KeyError,sqlite3.Error): t=None  # the link stays; only its title is unread
        task=dict(id=row['linked_task_id'],title=(t or {}).get('title') or '原作业')
    reviews=[]
    if 'review' in {r[1] for r in c.execute('PRAGMA table_info(calendar_events)')}:
        now=family_taxonomy.record_hash(record)
        for r in c.execute("SELECT id,version,title,day,start_time,end_time,status,review FROM calendar_events WHERE review<>'{}' ORDER BY day,id"):
            ctx=json.loads(r['review'])
            if ctx.get('child_id')==record['child_id'] and ctx.get('record_id')==record['id']:
                reviews.append(dict(id=r['id'],version=r['version'],title=r['title'],day=r['day'],start_time=r['start_time'],end_time=r['end_time'],
                                    status=r['status'],topic_id=ctx.get('topic_id',''),task_id=ctx.get('task_id',''),basis='current' if ctx.get('basis')==now else 'basis_changed'))
    # A current saved diagnosis (the diagnosis' own readers) whose whole evidence window is still what it ran on (the diagnosis'
    # own _outdated rule over _records/_pick: any corrected, re-dated, re-helped or new evidence makes it no source), then only
    # its knowledge-component names citing exactly this record (record:<id>). Another record (same title or not) or child is none.
    terms,ref=[],'record:%d'%record['id']
    window=family_diagnosis._records(c,record['child'])
    for d in family_diagnosis._current(c,record['child_id']):
        if family_diagnosis._outdated(d.get('evidence') or [],family_diagnosis._pick(window,d.get('subject') or '')): continue
        if not any(e.get('ref')==ref for e in d.get('evidence') or []): continue
        for comp in (d.get('diagnosis') or {}).get('knowledge_components') or []:
            if ref in (comp.get('evidence') or []) and str(comp.get('name') or '').strip():
                terms.append(dict(name=str(comp['name']).strip()[:60],created=str(d.get('created') or '')[:10],subject=d.get('subject') or ''))
    return dict(task=task,reviews=reviews,topic_hint=family_diagnosis.reviewed_hints(row).get('topic_hint',''),diagnosis_terms=terms)

def day_schedule(cal,child_id,day,rows):
    """One child's lessons (timetable slots as written, no clock) and plans that day; cancelled or completed plans are left
    out and counted. A plan whose task_id is a row already listed for this child only gives that row its time; any other
    task_id stays a plan of its own, marked as not merged, never guessed into a row."""
    if cal is None: return None
    listed={}
    for r in rows:
        for ident in [r.get('task_id')]+[m.get('task_id') for m in r.get('members') or []]:
            if ident: listed.setdefault(ident,r)
    lessons=[dict(id=t['id'],title=t['title'],source=t['source'],sessions=[dict(slot=s['slot'],title=s['title']) for s in t['sessions']])
             for t in cal['timetables'] if t['day']==day and t['child_id']==child_id]
    plans,left=[],dict(cancelled=0,completed=0)
    for e in cal['events']:
        if e['day']!=day or child_id not in e['child_ids']: continue
        if e['status'] in left: left[e['status']]+=1;continue
        entry=dict(id=e['id'],title=e['title'],start_time=e['start_time'],end_time=e['end_time'],location=e['location'],note=str(e['note'])[:600],
                   status=e['status'],source=e['source'],repeat=e['repeat']!='none' or bool(e.get('occurrence')),shared=len(e['child_ids'])>1,task_id=e.get('task_id') or '')
        # A family review stays its own plan: its original task is provenance in review, never this task_id join.
        # Its version too, so a card edits exactly the snapshot it showed (an ordinary plan's entry is unchanged).
        if e.get('review'): entry.update(review=e['review'],version=e['version'])
        row=listed.get(entry['task_id'])
        if row is not None:
            row.setdefault('times',[]).append(dict(id=e['id'],title=e['title'],start_time=e['start_time'],end_time=e['end_time']));continue
        if entry['task_id']: entry['unmerged']='关联的事项不在这一天这个孩子的清单里，没有合并，请核对。'
        plans.append(entry)
    plans.sort(key=lambda x:(not x['start_time'],x['start_time'],x['title']))
    return dict(lessons=lessons,plans=plans,**left)

def _sanitize_learning_clue(value):
    text=str(value or '').replace('%','％').replace('已掌握','近期表现稳定（线索）')
    return text

def due_family_reviews(child_id,day,today):
    """Read-only due/overdue family review plans for one child: never creates tables, calls models or mutates DB bytes."""
    if not child_id or not Path(DB).is_file(): return []
    import family_taxonomy
    try: c=connect_read_only()
    except sqlite3.Error: return []
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_events'").fetchone():
            return []
        cols={r[1] for r in c.execute('PRAGMA table_info(calendar_events)')}
        if 'review' not in cols: return []
        names={p['id']:p['name'] for p in profiles(c)}
        rows=c.execute("SELECT id,version,child_ids,title,category,day,start_time,end_time,location,note,status,repeat,until,review FROM calendar_events WHERE review<>'{}' AND status NOT IN ('completed','cancelled') AND repeat='none' ORDER BY day,start_time,id").fetchall()
        out=[]
        for e in rows:
            try:
                cids=json.loads(e['child_ids'] or '[]')
                rev=json.loads(e['review'] or '{}')
            except (ValueError,TypeError): continue
            if child_id not in cids or not isinstance(rev,dict) or not rev.get('record_id'): continue
            eday=str(e['day'] or '')
            if not family_agenda.exact_day(eday): continue
            if day==today:
                if eday>today: continue
            elif eday!=day:
                continue
            rec=c.execute('SELECT id,child,day,subject,title,note,source,attachments,created FROM records WHERE id=?',(rev['record_id'],)).fetchone()
            ok=rec is not None and rec['child']==names.get(rev.get('child_id')) and family_taxonomy.WRONG_SOURCE in (rec['source'] or '')
            bstate='missing' if not ok else 'current' if record_basis_hash(rec,rev['child_id'])==rev.get('basis') else 'basis_changed'
            overdue=eday<day
            days_over=(dt.date.fromisoformat(day)-dt.date.fromisoformat(eday)).days if overdue else 0
            out.append(dict(id=e['id'],version=e['version'],child_ids=cids,title=e['title'],category=e['category'],
                            day=eday,overdue=overdue,days_overdue=days_over,start_time=e['start_time'],end_time=e['end_time'],
                            location=e['location'],note=str(e['note'] or '')[:600],status=e['status'],repeat='none',until='',
                            review=dict({k:rev.get(k,'' if k!='record_id' else 0) for k in ('child_id','record_id','topic_id','task_id','basis')},
                                        basis_state=bstate,record_title=(rec['title'] or '') if ok else '',
                                        subject=(rec['subject'] or '') if ok else '')))
        return out
    except (sqlite3.Error,OSError,ValueError,TypeError,KeyError):
        return []
    finally:
        c.close()

def day_projection(inbox,cal,schedule_error,ts,records,child,day,today,learning=None,motivation_state=None):
    """One child's day for the web home and the Mac alike (/api/day and /api/state.today_view): the list
    (family_agenda.day_view), its lessons and plans, and the Monday-Sunday counts from the same rule run in memory over the
    same reads (never seven requests). Counts only, no rate or judgement. Nothing is collected, called or written."""
    out,week=None,[]
    for d in week_days(day):
        v=family_agenda.day_view(inbox,ts,records,child,d,today,family_wrong_review.SOURCE)
        s=day_schedule(cal,child['id'],d,[i for g in v['groups']+v['closed'] for i in g['items']])
        week.append(dict(day=d,open=v['counts']['open'],today=v['counts'].get('today',0),overdue=v['counts'].get('overdue',0),closed=v['counts']['closed'],upcoming=v['counts'].get('upcoming',0),
                         schedule=None if s is None else sum(len(t['sessions']) for t in s['lessons'])+len(s['plans'])))
        if d==day: out=dict(v,schedule=s,schedule_error=schedule_error)
    out['week']=week
    out['due_reviews']=due_family_reviews(child['id'],day,today)
    if learning is not None:
        out['learning']=learning
        # Keep wrong-book items synced with learning_view's full FSRS review_plan (which also reads current topic_retries).
        ev_by_id={e['record_id']:e for s in (learning.get('subjects') or []) for e in (s.get('evidence') or [])}
        for grp in out.get('wrong') or []:
            for w in grp.get('items') or []:
                ev=ev_by_id.get(w.get('id'))
                if not ev: continue
                if ev.get('review_plan') is not None: w['review_plan']=ev['review_plan']
                if ev.get('tags'): w['tags']=ev['tags']
    if motivation_state is not None:
        overdue_n=int((out.get('counts') or {}).get('overdue') or 0)
        due_n=len(out.get('due_reviews') or [])
        out['motivation']=family_motivation.build_parent_snapshot(
            child,records,today,motivation_state,overdue_count=overdue_n,due_review_count=due_n)
    return out

def motivation_snapshot_for_child(child_id):
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    with connect() as c:
        c.execute('BEGIN')
        children=profiles(c)
        child=next((p for p in children if p['id']==child_id),None) if child_id else (children[0] if children else None)
        if child is None:
            raise family_motivation.MotivationError('这个孩子的档案不存在，请刷新后重新选择',404,'child_missing')
        records=[dict(r) for r in c.execute('SELECT * FROM records WHERE child=? ORDER BY day DESC,id DESC',(child['name'],))]
        mot_state=family_motivation.read_state(c,child['id'],today)
    due_n=len(due_family_reviews(child['id'],today,today))
    return dict(ok=True,motivation=family_motivation.build_parent_snapshot(
        child,records,today,mot_state,overdue_count=0,due_review_count=due_n))

def save_motivation_profile(obj):
    if not isinstance(obj,dict):
        raise family_motivation.MotivationError('偏好设置格式不正确')
    child_id=obj.get('child_id')
    if not isinstance(child_id,str) or not child_id.strip():
        raise family_motivation.MotivationError('请先选择孩子')
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        children=profiles(c)
        child=next((p for p in children if p['id']==child_id),None)
        if child is None:
            raise family_motivation.MotivationError('这个孩子的档案不存在，请刷新后重新选择',404,'child_missing')
        family_motivation.save_profile(c,child['id'],obj)
        records=[dict(r) for r in c.execute('SELECT * FROM records WHERE child=? ORDER BY day DESC,id DESC',(child['name'],))]
        mot_state=family_motivation.read_state(c,child['id'],today)
    due_n=len(due_family_reviews(child['id'],today,today))
    return dict(ok=True,motivation=family_motivation.build_parent_snapshot(
        child,records,today,mot_state,overdue_count=0,due_review_count=due_n))

def assistant_ask(obj):
    """Read-only local intent parsing for the parent interactive assistant (0-DDL)."""
    if not isinstance(obj,dict):
        raise family_assistant.AssistantError('请求格式不正确')
    if set(obj)-{'child_id','text'}:
        raise family_assistant.AssistantError('包含未允许的字段')
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    child_id=obj.get('child_id','')
    with connect() as c:
        c.execute('BEGIN')
        children=profiles(c)
        child=next((p for p in children if p['id']==child_id),None) if child_id else (children[0] if children else None)
        if child is None:
            raise family_assistant.AssistantError('这个孩子的档案不存在，请刷新后重新选择',404,'child_missing')
        records=[dict(r) for r in c.execute('SELECT * FROM records WHERE child=? ORDER BY day DESC,id DESC LIMIT 80',(child['name'],))]
        mot_state=family_motivation.read_state(c,child['id'],today)
    due_list=due_family_reviews(child['id'],today,today)
    return family_assistant.parent_reply(child,obj.get('text',''),today,records,due_reviews=due_list,overdue_count=0,mot_snap=mot_state)

def assistant_confirm(obj):
    """Execute one explicit parent-confirmed assistant action through existing guarded stores."""
    if not isinstance(obj,dict):
        raise family_assistant.AssistantError('确认请求格式不正确')
    action=obj.get('action','')
    payload=obj.get('payload')
    req_key=obj.get('request_key','')
    if not isinstance(payload,dict):
        raise family_assistant.AssistantError('缺少操作内容')
    child_id=payload.get('child_id','')
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    with connect() as c:
        c.execute('BEGIN')
        child=next((p for p in profiles(c) if p['id']==child_id),None)
    if child is None:
        raise family_assistant.AssistantError('这个孩子的档案不存在，请刷新后重新选择',404,'child_missing')
    if action in ('save_wrong','save_progress'):
        title=str(payload.get('title') or '').strip()
        note=str(payload.get('note') or '').strip()
        subj=str(payload.get('subject') or '科目待定').strip() or '科目待定'
        day=str(payload.get('day') or today).strip()
        if not title:
            raise family_assistant.AssistantError('缺少记录标题')
        cat='学习进展' if action=='save_wrong' else (payload.get('category') if payload.get('category') in ('学习进展','兴趣') else '学习进展')
        src=family_wrong_review.SOURCE if action=='save_wrong' else '家长网页记录'
        rec_payload=dict(child=child['name'],day=day,category=cat,subject=subj,title=title[:120],note=note[:1000],source=src)
        if isinstance(req_key,str) and req_key.strip():
            rec_payload['request_key']=req_key.strip()[:80]
        saved=save_record(rec_payload)
        return dict(ok=True,action=action,record_id=saved.get('record_id'),message='已记入错题本（自动纳入复习优先级）。' if action=='save_wrong' else '已记入学习进展，并同步点亮孩子成长墙。')
    if action=='defer_due_reviews':
        ids=payload.get('event_ids')
        if not isinstance(ids,list) or not ids:
            raise family_assistant.AssistantError('今天没有可顺延的到期复习')
        tomorrow=(dt.date.fromisoformat(today)+dt.timedelta(days=1)).isoformat()
        due_map={x['id']:x for x in due_family_reviews(child['id'],today,today)}
        cal_store=family_calendar.Store(connect,profiles,DATA)
        deferred=0
        for eid in ids[:10]:
            ev=due_map.get(eid)
            if not ev: continue
            cal_store.save(dict(
                id=ev['id'],version=ev.get('version',0),child_ids=ev.get('child_ids') or [child['id']],
                title=ev['title'],category='study',day=tomorrow,
                start_time=ev.get('start_time',''),end_time=ev.get('end_time',''),
                location=ev.get('location',''),note=ev.get('note',''),
                status=ev.get('status','confirmed'),repeat='none',until='',
            ),review_check=calendar_review_check)
            deferred+=1
        return dict(ok=True,action=action,deferred=deferred,next_day=tomorrow,message=f'已将 {deferred} 项家庭复习顺延到明天（{tomorrow}），今晚安心减压休息。')
    raise family_assistant.AssistantError('不支持的确认操作')

RETRY_WORDS={'independent_correct':'独立作答 · 对','independent_wrong':'独立作答 · 错','not_independent':'有帮助，不算独立',
             'parent_check':'待家长核对，不算独立','not_new':'题目见过，不算新题'}

def _epoch_day(value):
    try: return dt.datetime.fromtimestamp(float(value),dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    except (TypeError,ValueError,OverflowError,OSError): return '日期未知'

def learning_view(c,child,ts,today=None):
    """One child's learning evidence by subject, read only. The child's side: each wrong record with its correction state,
    its own original task (explicit link, same child) and each saved topic diagnosis as current basis or history, with the
    new attempts and their help or independence (record_topic_basis, the rule the task card counts). Course-progress
    records are listed apart with their own saved source; no author is inferred from the category. No table is created and
    nothing inferred: no record is no evidence, never zero mastery, and there is no percentage."""
    import family_taxonomy, family_fsrs, family_subject_tags
    today_iso=today or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    tables=topic_tables(c)
    rows=[dict(r) for r in c.execute('SELECT id,child,day,category,subject,title,note,source,attachments,created,linked_task_id,followup_kind,related_record_id,assistance,practice_relation FROM records WHERE child=? ORDER BY day DESC,id DESC',(child['name'],))]
    family_taxonomy.mark_followup_basis(c,rows)  # 错题本同一读法：识别更正改了题面/原答之前的订正/复测只作历史
    by_task={t['id']:t for t in ts};followups={};pack=[]
    for r in rows:
        if r['followup_kind'] in family_agenda.CORRECTION_KINDS and r['related_record_id'] is not None: followups.setdefault(r['related_record_id'],[]).append(r)
    def topic_name(ident):
        if not pack:
            try: pack.append(family_taxonomy.load_pack())
            except Exception: pack.append(None)
        topic=pack[0]['by_id'].get(ident) if pack[0] else None
        return (topic.get('name') or ident,True) if topic else (ident or '知识点未写明',False)
    def subject_of(r):
        s=str(r['subject'] or '').strip()
        return family_agenda.SUBJECT_GENERAL if s=='综合' else s or family_agenda.SUBJECT_UNKNOWN
    progress_att_ids=[]
    for r in rows:
        if (r['category']=='学习进展' and r['source']=='家长网页记录' and not r['followup_kind'] and r['related_record_id'] is None and not r['linked_task_id']):
            progress_att_ids.extend(json.loads(r['attachments'] or '[]'))
    uploads_by_id={}
    if progress_att_ids:
        uniq_ids=list(dict.fromkeys(i for i in progress_att_ids if isinstance(i,str) and i))
        for i in range(0,len(uniq_ids),500):
            chunk=uniq_ids[i:i+500]
            for u in c.execute('SELECT id,name,mime,size FROM uploads WHERE id IN ('+','.join('?'*len(chunk))+')',chunk):
                uploads_by_id[u['id']]=dict(id=u['id'],name=u['name'],mime=u['mime'],size=u['size'])
    entries=[]
    for r in rows:
        if r['category']=='课程进度' and r['source']!=family_wrong_review.SOURCE:
            note=str(r['note'] or '')
            entries.append(dict(kind='course',record_id=r['id'],subject=subject_of(r),day=r['day'] or '',title=r['title'] or '未写标题',note=note[:300],
                                note_truncated=len(note)>300,source=r['source'] or '出处未写明'))
            continue
        if (r['category']=='学习进展' and r['source']=='家长网页记录' and not r['followup_kind'] and r['related_record_id'] is None
                and not r['linked_task_id']):
            note=str(r['note'] or '')
            # 同一原记录的原件（原 uploads 表的名称/类型/大小，不复制）与超过600字时的完整原话，供主卡就地重开。
            atts=json.loads(r['attachments'] or '[]')
            originals=[uploads_by_id[i] for i in atts if i in uploads_by_id]
            entries.append(dict(kind='progress',record_id=r['id'],subject=subject_of(r),day=r['day'] or '',title=r['title'] or '未写标题',
                                note=note[:600],note_truncated=len(note)>600,created=r['created'] or '',attachments=atts,originals=originals,
                                full_note=note if len(note)>600 else ''))
            continue
        if r['source']!=family_wrong_review.SOURCE: continue
        later=sorted(followups.get(r['id'],[]),key=lambda f:(f['created'] or '',f['id']))
        # 同一最终派生状态（错题本 day_view 同一 followup_state）：当前依据待核或家长核定不算错时优先；识别更正改了题面/原答之前的
        # 订正/复测只作历史（旧尝试仍在历史里，不当当前完成或掌握），之后新记的订正或复测照常算。
        state=family_taxonomy.followup_state(r['note'],later)
        basis=family_taxonomy.basis_state(r['note']);pending=family_taxonomy.pending_reason(r['note'])
        stale=any(f.get('followup_basis')=='history' for f in later)
        task=by_task.get(r['linked_task_id'] or '');task=task if task and task.get('child')==child['name'] else None
        lines,topics,last,diagnosed,current_retries=[['原错题',' · '.join(x for x in [r['day'],state] if x)]],[],None,set(),[]
        for b in record_topic_basis(c,r,child['id'],tables):
            name,known=topic_name(b['topic_id']);when=_epoch_day(b['created_at']);diagnosed.add((b['topic_id'],b['record_hash']))
            topics.append(dict(topic_id=b['topic_id'],name=name,known=known,basis='current' if b['current'] else 'history',state='diagnosed'))
            if not b['current']:
                lines.append(['历史诊断',name+' · '+when+' · 原错题之后已更正，只作历史，不算当前进展']);continue
            lines.append(['知识点诊断',name+' · '+when+' · 答了'+str(b['answered'])+'题'+('，其中'+str(b['helped'])+'题看过说明' if b['helped'] else '')])
            for a in b['retries']:
                current_retries.append(a)
                lines.append(['新题再试',('当时结果 · ' if a.get('stored_outcome') else '')+_epoch_day(a['created_at'])+' · '+RETRY_WORDS.get(a.get('stored_outcome') or a['outcome'],'结果未写明')
                              +(' · 孩子原答 '+str(a['answer'])[:80] if a['answer'] else '')+((' · 现在：' if a['outcome']=='not_new' else ' · 现在待核：')+a['evidence_note'] if a.get('stored_outcome') else '')])  # saved grade as 当时结果, state 现在待核 / 现在：原题
                if a['outcome'] in ('independent_correct','independent_wrong'): last=a['outcome']
                elif a.get('stored_outcome'): last='seen' if a['outcome']=='not_new' else 'pending'
        # A topic the parent linked and has not diagnosed: its saved name and date, linked/pending, never a clue or mastery.
        for l in record_topic_links(c,r,child['id'],tables,diagnosed):
            name,known=topic_name(l['topic_id']) if l['pack_sha']==family_taxonomy.TAXONOMY_SHA else (l['topic_id'],False);when=_epoch_day(l['created_at'])
            topics.append(dict(topic_id=l['topic_id'],name=name,known=known,basis='current' if l['current'] else 'history',state='linked'))
            lines.append(['已关联知识点',name+' · '+when+' · 家长确认关联，待诊断'] if l['current'] else ['历史关联',name+' · '+when+' · 原错题之后已更正，只作历史，不算当前进展'])
        current=any(t['basis']=='current' and t['state']=='diagnosed' for t in topics)
        linked=any(t['basis']=='current' and t['state']=='linked' for t in topics)
        nxt=('一次答对还不等于掌握；之后再独立做一道没见过的同类题。' if last=='independent_correct' else
             '这题还没独立做对；回原错题看说明，再另试一道新题。' if last=='independent_wrong' else
             '这次新题再试的当时结果现在待核；核对前不算当前进展，一次结果也不等于掌握。' if last=='pending' else
             '这次再试的是原错题里出现过的原题，不算独立新题；之后再独立做一道没见过的同类题。' if last=='seen' else
             '已有知识点线索，还没有独立再试。' if current else
             '已关联知识点，待诊断；关联不等于掌握。' if linked else
             '原错题已更正；需要时按更正后的错题重新诊断。' if topics else
             '还没有知识点诊断；可从原作业的错题卡开始。' if subject_of(r)=='数学' and task else '知识点尚未评估。')
        if state=='待订正': nxt='先订正。'+('之前的订正/复测只作历史。' if stale else '')+nxt
        if basis=='not_wrong': nxt='家长核定：'+pending+'。不计答错、知识点或掌握。'
        elif basis=='pending': nxt='待核：'+pending+'。核对题面与原答前不计答错、知识点或掌握。'+('之前的订正/复测只作历史。' if later else '')
        note=str(r['note'] or '');atts_list=json.loads(r['attachments'] or '[]')
        rec_basis=record_basis_hash(r,child['id'])
        review_plan=family_fsrs.schedule_wrong(r,later,current_retries,today_iso)
        tags=family_subject_tags.extract_tags(subject_of(r),r['title'] or '',note,[t['name'] for t in topics if t['basis']=='current' and t['known']])
        entry=dict(kind='wrong',record_id=r['id'],subject=subject_of(r),day=r['day'] or '',title=r['title'] or '未写标题',note=note[:600],created=r['created'] or '',
                   attachments=atts_list,full_note=note if len(note)>600 else '',
                   note_truncated=len(note)>600,state=state,basis=rec_basis,task_id=task['id'] if task else '',task_title=task.get('title','') if task else '',
                   topics=topics,lines=lines,next=nxt)
        if review_plan is not None: entry['review_plan']=review_plan
        if tags: entry['tags']=tags
        entries.append(entry)
    status=family_taxonomy.pack_status()
    subjects=[dict(subject=key,course=[e for e in items if e['kind']=='course'],evidence=[e for e in items if e['kind']=='wrong'],progress=[e for e in items if e['kind']=='progress'])
              for key,items in family_agenda.subject_filed(entries,lambda e:e['subject'])]
    subject_diagnoses,diagnosis_due={},[]
    saved_diags=family_diagnosis._current(c,child['id'])
    if saved_diags:
        diag_window=family_diagnosis._records(c,child['name'])
        by_ref={'record:%d'%x['id']:x for x in diag_window}
        seen_subj=set()
        for d in saved_diags:
            subj=str(d.get('subject') or '').strip() or family_agenda.SUBJECT_UNKNOWN
            if subj in seen_subj: continue
            seen_subj.add(subj)
            comps=[]
            for comp in (d.get('diagnosis') or {}).get('knowledge_components') or []:
                usable=[dict(ref=ref,id=family_diagnosis._ref_id(ref),kind=family_diagnosis._kind(by_ref[ref]),day=by_ref[ref].get('day') or '')
                        for ref in dict.fromkeys(comp.get('evidence') or []) if ref in by_ref]
                is_due=family_diagnosis._is_due(comp,today_iso)
                rec_id=family_diagnosis._follow_record(usable,lambda e:e['kind']=='wrong_question')
                kc=dict(name=_sanitize_learning_clue(comp.get('name','')),
                        error_type=_sanitize_learning_clue(comp.get('error_type','')),
                        misconception=_sanitize_learning_clue(comp.get('misconception','')),
                        status=_sanitize_learning_clue(comp.get('status','')),
                        suggestion=_sanitize_learning_clue(comp.get('suggestion','')),
                        review_on=str(comp.get('review_on') or ''),
                        due=is_due,record_id=rec_id)
                comps.append(kc)
                if is_due:
                    diagnosis_due.append(dict(subject=subj,name=kc['name'],error_type=kc['error_type'],
                                              review_on=kc['review_on'],suggestion=kc['suggestion'],record_id=rec_id))
            subject_diagnoses[subj]=dict(
                created=str(d.get('created') or '')[:10],
                summary=_sanitize_learning_clue((d.get('diagnosis') or {}).get('summary','')),
                evidence_changed=family_diagnosis._outdated(d.get('evidence') or [],family_diagnosis._pick(diag_window,d.get('subject') or '')),
                due_count=sum(1 for k in comps if k['due']),
                components=comps)
        diagnosis_due.sort(key=lambda x:x['review_on'])
    wrong_entries=[e for e in entries if e['kind']=='wrong']
    priority_focus=[]
    for e in wrong_entries:
        p=e.get('review_plan')
        if not p: continue
        if not p.get('due_now') and e.get('state')!='待订正': continue
        priority_focus.append(dict(
            record_id=e['record_id'],subject=e['subject'],title=_sanitize_learning_clue(e['title']),day=e['day'],
            state=e['state'],basis=e['basis'],task_id=e['task_id'],task_title=_sanitize_learning_clue(e['task_title']),
            recommended_days=p['recommended_days'],next_review_on=p['next_review_on'],
            due_now=p['due_now'],overdue_days=p['overdue_days'],urgency=p['urgency'],
            stage_label=p['stage_label'],reason=p['reason'],
            tags=[t['name'] for t in (e.get('tags') or [])[:2]]))
    priority_focus.sort(key=lambda x:(-x['urgency'],-x['overdue_days'],x['day'],x['record_id']))
    priority_focus=priority_focus[:3]
    tag_summary=family_subject_tags.summarize_by_subject(wrong_entries)
    out_learning=dict(subjects=subjects,pack=dict(installed=bool(status.get('installed')),message=str(status.get('message') or '')))
    if subject_diagnoses: out_learning['subject_diagnoses']=subject_diagnoses
    if diagnosis_due: out_learning['diagnosis_due']=diagnosis_due
    if priority_focus: out_learning['priority_focus']=priority_focus
    if tag_summary: out_learning['tag_summary']=tag_summary
    return out_learning

def topic_tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('topic_links','topic_diagnoses','topic_diagnosis_items','topic_retries','topic_basis_voids')")}

def record_basis_hash(r,child_id):
    """One wrong record's present basis over the same fields the wrong-record card reads, so it is the card's own basis."""
    import family_taxonomy
    return family_taxonomy.record_hash({k:r[k] for k in ('id','child','day','subject','title','note','source','attachments','created')}|dict(child_id=child_id))

def record_topic_links(c,r,child_id,tables,diagnosed=()):
    """The parent's confirmed topic links of one wrong record that no saved diagnosis of the same topic on the same basis
    already shows. On each basis (record_hash) the latest saved link is the parent's choice there; only a confirmed one with
    a topic names a topic, an unclear, no-match or candidate one names none. Current on the record's present basis, else
    history. Read only: a missing topic_links table gives none and nothing is created."""
    if 'topic_links' not in tables: return []
    now,latest=record_basis_hash(r,child_id),{}
    for l in c.execute('SELECT topic_id,state,record_hash,pack_sha,created_at FROM topic_links WHERE child_id=? AND record_id=? ORDER BY id',(child_id,str(r['id']))):
        latest[l['record_hash']]=l
    return sorted((dict(topic_id=l['topic_id'],pack_sha=l['pack_sha'],current=digest==now,created_at=l['created_at']) for digest,l in latest.items()
                   if l['state']=='confirmed' and l['topic_id'] and (l['topic_id'],digest) not in diagnosed),key=lambda x:x['created_at'])

def record_topic_basis(c,r,child_id,tables):
    """Every saved topic diagnosis of one wrong record, each the current basis (the record's present record_hash, no void)
    or history, with the answers it holds and the new attempts saved on a current one. The one rule the task card
    (task_progress) and the learning view both read, so a record gives the same numbers in both. No table, no write."""
    if 'topic_diagnoses' not in tables: return []
    import family_taxonomy
    now,out=record_basis_hash(r,child_id),[]
    try: pack=family_taxonomy.load_pack()
    except (family_taxonomy.TaxonomyError,OSError,ValueError): pack=None
    for d in c.execute('SELECT id,record_hash,topic_id,created_at,pack_sha FROM topic_diagnoses WHERE child_id=? AND record_id=? ORDER BY id',(child_id,str(r['id']))).fetchall():
        voided='topic_basis_voids' in tables and c.execute('SELECT 1 FROM topic_basis_voids WHERE diagnosis_id=?',(d['id'],)).fetchone() is not None
        current=d['record_hash']==now and not voided
        answered,helped=c.execute("SELECT COUNT(*),COALESCE(SUM(help!=''),0) FROM topic_diagnosis_items WHERE diagnosis_id=? AND kind='answer'",(d['id'],)).fetchone() if 'topic_diagnosis_items' in tables else (0,0)
        retries=[dict(x) for x in c.execute('SELECT outcome,answer,created_at,qid,topic_id,taxonomy_verdict,deeptutor FROM topic_retries WHERE diagnosis_id=? AND child_id=? AND record_id=? AND record_hash=? ORDER BY id',
                                             (d['id'],child_id,str(r['id']),now))] if current and 'topic_retries' in tables else []
        prior=family_taxonomy.prior_original(c,dict(r)) if retries else None  # current basis: the original then was this version
        for x in retries:  # the one read-only evidence rule of the panel and list (family_taxonomy.evidence_view); the saved row is unchanged
            shown,note=family_taxonomy.evidence_view(x,pack if d['pack_sha']==family_taxonomy.TAXONOMY_SHA else None,prior)
            if shown!=x['outcome']: x.update(stored_outcome=x['outcome'],outcome=shown,evidence_note=note)
        out.append(dict(topic_id=d['topic_id'],record_hash=d['record_hash'],current=current,created_at=d['created_at'],answered=answered,helped=helped,retries=retries))
    return out

MATERIAL_ROLES={'school':'学校消息原件','reported_homework':'孩子报来的作业','same_task':'这项作业里上传的','saved_answer':'已保存的作答','record':'家庭记录附件'}
MATERIAL_SAVED=dict(state='saved',label='原件已保存',summary='',unclear=[],explanation='')

def homework_material_state(view,ident):
    """One file's existing reading state from its message's saved interpretation (family_media.draft_view); a file without one
    is a saved original that was not read automatically. The summary is the saved note of that same file, never a new reading."""
    if not isinstance(view,dict): return dict(MATERIAL_SAVED)
    state,explanation=view.get('state'),str(view.get('explanation') or '')
    if state=='ready':
        draft=view.get('draft') if isinstance(view.get('draft'),dict) else {}
        if 'originals' in draft:
            entry=next((o for o in draft.get('originals') or [] if isinstance(o,dict) and o.get('upload_id')==ident),None)
        else: entry=draft if ident in (view.get('upload_ids') or []) else None
        if entry is None: return dict(MATERIAL_SAVED)
        unclear=[str(u).strip() for u in entry.get('uncertainties') or [] if str(u).strip()][:3]
        summary=str(entry.get('note') or entry.get('title') or '').strip()
        return dict(state='partial' if unclear else 'ready',label='已整理，有看不清的地方' if unclear else '已整理',
                    summary=summary[:240],summary_truncated=len(summary)>240,unclear=unclear,explanation=explanation,updated=str(view.get('updated') or ''))
    if state=='unavailable': return dict(MATERIAL_SAVED,state='unread',label='尚未读清',explanation=explanation)
    if state=='error': return dict(MATERIAL_SAVED,state='error',label='整理没有成功',explanation=explanation)
    if state=='pending': return dict(MATERIAL_SAVED,state='pending',label='等待后台整理',explanation=explanation)
    return dict(MATERIAL_SAVED)

def material_page_words(pages):
    """[1,2,3,5] -> '1–3、5'; page numbers only as the code computed them."""
    runs=[]
    for page in pages:
        if runs and page==runs[-1][1]+1: runs[-1][1]=page
        else: runs.append([page,page])
    return '、'.join(str(a) if a==b else '%d–%d'%(a,b) for a,b in runs)

def pdf_material_state(document):
    """One page-path original's saved page groups (family_pdf_material.view) on the existing material card: covered and
    pending pages exactly as the code computed them, the saved note only as a bounded reference, and a doubt its reader
    scoped as a missing execution resource (an audio, an unattached sheet) kept apart from an unclear reading. Unscoped
    doubts stay original-wide. Nothing is read again; no page beyond a saved group is claimed."""
    count=document.get('page_count');done=list(document.get('processed_pages') or []);pending=list(document.get('pending_pages') or [])
    entries=[]
    for batch in document.get('batches') or []:
        draft=batch.get('draft') if isinstance(batch,dict) and isinstance(batch.get('draft'),dict) else {}
        entries+=[o for o in draft['originals'] if isinstance(o,dict) and o.get('upload_id')==document.get('upload_id')] if 'originals' in draft else [draft]
    unclear,missing=[],[]
    for entry in entries:
        kinds={str(s.get('uncertainty') or '').strip():s.get('kind') for s in entry.get('uncertainty_scopes') or [] if isinstance(s,dict)}
        for doubt in entry.get('uncertainties') or []:
            text=str(doubt).strip()
            if text: (missing if kinds.get(text)=='resource' else unclear).append(text)
    unclear,missing=list(dict.fromkeys(unclear))[:3],list(dict.fromkeys(missing))[:3]
    summary='\n'.join(n for n in (str(e.get('note') or e.get('title') or '').strip() for e in entries) if n)
    scope=('共%d页，'%count if count else '')+('已整理第%s页'%material_page_words(done) if done else '尚未整理任何页')+('，第%s页未整理'%material_page_words(pending) if pending else '')
    if document.get('state')=='error': state,label='error','整理没有成功'
    elif document.get('complete') and document.get('requirements_complete'):
        state,label=('partial','已整理全部%d页，有看不清的地方'%count) if unclear else ('ready','已整理全部%d页'%count)
    elif document.get('complete'): state,label='partial','已读全部%d页，行动要求待整理'%count
    elif done: state,label='partial','已整理%d/%d页'%(len(done),count)
    else: state,label='pending','等待后台整理'
    updated=max((str(b.get('updated') or '') for b in document.get('batches') or [] if isinstance(b,dict)),default='')
    return dict(state=state,label=label,summary=summary[:240],summary_truncated=len(summary)>240,unclear=unclear,missing=missing,scope=scope,
                explanation=str(document.get('explanation') or ''),updated=updated)

def homework_material_states(c,context):
    """Read only: no model, job, conversion, render or collector is started; an unreadable interpretation leaves the file
    as a saved original. A PDF/DOCX/PPTX/XLSX original shows its own saved page groups (family_pdf_material.view, same
    source/child/message/authorization/hash checks) and an image its saved draft (family_media.draft_view)."""
    states={}
    if not context.get('school'): return states
    try:
        import family_media,family_pdf_material
        store=agent_store(read_only=True)
    except Exception: return states
    for source,message,ids in context['school']:
        try: view=family_media.draft_view(store,c,source,message)
        except Exception: view=None
        try: pdf=family_pdf_material.view(store,c,source,message)
        except Exception: pdf=None
        documents={d['upload_id']:d for d in (pdf.get('documents') or [pdf]) if isinstance(d,dict) and d.get('upload_id')} if isinstance(pdf,dict) else {}
        for ident in ids:
            mime=str((context.get('allowed',{}).get(ident) or {}).get('mime') or '')
            if ident in documents: states[ident]=pdf_material_state(documents[ident])
            elif isinstance(pdf,dict) and pdf.get('state')=='unavailable' and mime in family_pdf_material.ORIGINALS:
                states[ident]=dict(MATERIAL_SAVED,state='unread',label='尚未读清',explanation=str(pdf.get('explanation') or ''))
            else: states[ident]=homework_material_state(view,ident)
    return states

def connect_read_only():
    """The database file as it is, opened read-only: no table is created or migrated; an absent file or table is the caller's error, never a new file."""
    c=sqlite3.connect(Path(DB).absolute().as_uri()+'?mode=ro',uri=True,factory=_CachedConnection);c.row_factory=sqlite3.Row;return c

def agent_store(read_only=False):
    # A pure read reuses the store's existing initialize=False over the read-only connection; every write path keeps the initialized store.
    if read_only: return family_agent.Store(connect_read_only,profiles,DATA,initialize=False,app=SimpleNamespace(**globals()))
    return family_agent.Store(connect,profiles,DATA,app=SimpleNamespace(**globals()))

def settings_store():
    return family_settings.Store(SimpleNamespace(**globals()))

def teacher_store():
    return family_teachers.Store(SimpleNamespace(**globals()))

def study_store():
    return family_study.Store(SimpleNamespace(**globals()))

def guided_store():
    return family_guided.Store(SimpleNamespace(**globals()))

def wrong_review_store():
    return family_wrong_review.Store(SimpleNamespace(**globals()))

def diagnosis_run(obj):
    if not isinstance(obj,dict) or set(obj)-{'child_id','subject'}: raise ValueError('诊断请求字段不正确')
    return family_diagnosis.diagnose(SimpleNamespace(**globals()),clean(obj,'child_id',80),clean(obj,'subject',80),data_path=DATA)

def goal_store():
    return family_goals.Store(SimpleNamespace(**globals()))

def goals_snapshot():
    snap=goal_store().snapshot()
    # ③⑤ read-only: current wrong-question diagnoses and due re-checks per child; never calls the model.
    now=dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    try:
        snap['diagnosis']={p['id']:family_diagnosis.overview(SimpleNamespace(**globals()),p['id'],now) for p in snap['children']}
        with connect() as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_jobs'").fetchone():
                # A background diagnosis that stopped after its retry cap says why, so the parent can use the button.
                for child_id,view in snap['diagnosis'].items():
                    for s in view['subjects']:
                        row=c.execute('SELECT error FROM agent_jobs WHERE id=? AND done=0 AND attempts>=?',('diagnosis:'+child_id+':'+s['subject'],family_agent.MAX_ATTEMPTS)).fetchone()
                        if row and (s['diagnosis'] is None or s['evidence_changed']): s['auto_paused']=row['error'] or '后台诊断暂未成功。'
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
        snap['diagnosis']={};snap['diagnosis_error']='错题诊断暂时无法读取；错题原记录仍在，可稍后更新显示。'
    return snap

def calendar_store():
    return family_calendar.Store(connect,profiles,DATA)

def calendar_snapshot(start,end):
    # A read, like schedule_read: the tables as they are (initialize=False); only the save routes initialize the store.
    result=review_basis(family_calendar.Store(connect,profiles,DATA,initialize=False).snapshot(start,end))
    result.update(family_agenda.snapshot(SimpleNamespace(**globals()),start,end))
    return result

def calendar_subscription():
    # A read: the saved series as they are (initialize=False, no table or column added); only the save routes initialize.
    events=family_calendar.Store(connect,profiles,DATA,initialize=False).subscription_events()
    linked={e['task_id'] for e in events if e.get('task_id')}
    states={}
    with connect() as c:
        c.execute('BEGIN')
        children=profiles(c)
        by_name={p['name']:p['id'] for p in children}
        updates={r['id']:r['status'] for r in c.execute('SELECT id,status FROM task_updates')}
        for task in tasks(c):
            if task['id'] not in linked: continue
            if task['child'] not in by_name or task['id'] in states:
                raise family_calendar.CalendarError('关联事项的孩子归属无法核对',503,'calendar_task_error')
            states[task['id']]={by_name[task['child']]:task_status(task,updates.get(task['id']))}
    if linked-set(states) or any(e.get('task_id') and not set(states[e['task_id']])<=set(e['child_ids']) for e in events):
        raise family_calendar.CalendarError('关联事项或参加孩子无法核对',503,'calendar_task_error')
    namespace=os.environ.get('FAMILY_CALENDAR_ID') or os.environ.get('FAMILY_HOST') or 'local-family-learning'
    return family_calendar.render_ics(events,children,dt.datetime.now(dt.timezone.utc),namespace,states)

def reading_store():
    return family_reading.Store(connect,profiles,tasks,cover_original=lambda c,ident:family_preview.read_upload(DATA,c,ident))

def print_store():
    # Resolve DATA and connect at request time, including isolated test instances.
    return family_print.PrintStore(DATA,connect)

def printer_config():
    path=DATA/'打印机配置.json'
    if not path.exists() and not path.is_symlink(): return dict(printers=[],error='')
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>16384: raise ValueError()
        def unique_pairs(pairs):
            obj={}
            for key,value in pairs:
                if key in obj: raise ValueError()
                obj[key]=value
            return obj
        config=json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique_pairs)
        if not isinstance(config,dict) or set(config)!={'printers'}: raise ValueError()
        printers=config['printers']
        if not isinstance(printers,list) or len(printers)>20: raise ValueError()
        seen=set()
        for printer in printers:
            if not isinstance(printer,dict) or set(printer)!={'name','label','color','duplex'}: raise ValueError()
            name=family_print.printer_name(printer['name'])
            label=printer['label']
            if name in seen or not isinstance(label,str) or not label.strip() or len(label)>100 or any(ord(c)<32 or ord(c)==127 for c in label): raise ValueError()
            if type(printer['color']) is not bool or type(printer['duplex']) is not bool: raise ValueError()
            seen.add(name)
        return dict(printers=printers,error='')
    except (OSError,UnicodeError,ValueError,TypeError):
        return dict(printers=[],error='打印机配置无法读取，请由管理员检查；当前未授权打印机。')

def authorized_printer(name, *, color='monochrome', sides='one-sided'):
    config=printer_config()
    if config['error']: raise family_print.PrintError(config['error'],'printer_configuration_error',503)
    family_print.printer_name(name)
    printer=next((p for p in config['printers'] if p['name']==name),None)
    if printer is None: raise family_print.PrintError('打印机未授权，请先配置家庭打印机','printer_not_authorized',403)
    if not isinstance(color,str) or color not in family_print.COLORS or not isinstance(sides,str) or sides not in family_print.SIDES:
        raise family_print.PrintError('单双面或颜色设置不正确')
    if color=='color' and not printer['color']: raise family_print.PrintError('该打印机未授权彩色打印')
    if sides!='one-sided' and not printer['duplex']: raise family_print.PrintError('该打印机未授权双面打印')
    return printer

def clean(obj, key, limit=4000):
    value=obj.get(key,'')
    if not isinstance(value,str) or len(value)>limit: raise ValueError('字段格式或长度不正确')
    return value.strip()

def record_result(connection,ident,replayed=False):
    row=connection.execute('SELECT id,child,source,care_choice,care_review_on FROM records WHERE id=?',(ident,)).fetchone()
    result=dict(ok=True,record_id=ident,replayed=replayed,record=dict(row))
    if row['source'].startswith('陪伴建议:'):
        notes=care_notes(connection)
        item=next((item for item in notes['items'] if item['id']==row['source'][len('陪伴建议:'):]),None)
        if item is not None and item['child']!=child_names(connection).get(row['child']): item=None
        result['care']=({key:item[key] for key in ['id','child','care_choice','care_review_on','choice_record_id',
                                                 'review_status','review_on','expires_on','review_state_source']}
                        if item is not None and not notes['error'] else None)
        result['care_error']=notes['error'] or ('' if item is not None else '建议当前无法读取，保存回执不表示当前安排已核对。')
    return result

RECORD_TASK_MISMATCH='关联事项不存在或孩子归属不一致，请从原事项重新打开'
VIDEO_TRANSCRIPT_GUARD='video_transcript_guard'

def video_transcript_guard(obj):
    """The optional proof a correction carries that its transcript was reviewed against one original of this same saved record
    at the version GET /api/record/video named: exactly upload_id and expected_fingerprint, the record being the correction's own
    id, and only together with an explicit transcript field. Structure is checked here before any connection; the facts are
    re-read inside the save transaction by family_task_video.guard. It is never stored or echoed and proves no machine origin:
    without it every earlier contract (hand-typed, voice or task-feedback transcripts, an omitted transcript keeping the old text) is unchanged."""
    if VIDEO_TRANSCRIPT_GUARD not in obj: return None
    if 'transcript' not in obj: raise RecordError('转写核对依据只随明确填写的转写一起提交',400,'video_transcript_guard_invalid')
    try: return family_task_video.guard_request(obj[VIDEO_TRANSCRIPT_GUARD],obj.get('id'))
    except family_agent.AgentError: raise RecordError('转写核对依据格式不正确，或不是对已保存记录的更正',400,'video_transcript_guard_invalid') from None

def record_task(c,task_id,child,missing=None):
    """The one rule for hanging a record on a task, by feedback source or by the parent's explicit link: an existing task of the same child."""
    task=next((task for task in tasks(c) if task['id']==task_id),None)
    if task is None and missing is not None: raise missing
    if task is None or task['child']!=child: raise RecordError(RECORD_TASK_MISMATCH,409,'record_task_mismatch')
    return task

def save_record(obj,care_only=False,connection=None):
    receipt={}
    try: return _save_record(obj,care_only,receipt,connection)
    except (ValueError,TypeError) as error:
        if not care_only: raise
        failure=error if isinstance(error,RecordError) else RecordError(str(error))
        failure.request_known=receipt.get('known',False)
        failure.not_saved=receipt.get('checked',False) and not failure.request_known
        raise failure

def _save_record(obj,care_only,receipt,connection=None):
    child=clean(obj,'child',100)
    day=clean(obj,'day',10); dt.date.fromisoformat(day)
    category=clean(obj,'category',20)
    if category not in CATEGORIES: raise ValueError('记录类型不正确')
    title=clean(obj,'title',200)
    if not title: raise ValueError('请填写记录标题')
    subject=clean(obj,'subject',80);note=clean(obj,'note');source=clean(obj,'source',200)
    if category=='课程进度' and (not subject.strip() or not note.strip()):
        raise RecordError('课程进度请填写科目，以及课堂讲到哪里或老师的具体要求')
    request_key=clean(obj,'request_key',128)
    if request_key and not re.fullmatch(r'[A-Za-z0-9_-]{16,128}',request_key): raise RecordError('提交标识格式不正确')
    if care_only and (obj.get('id') not in (None,'') or not source.startswith('陪伴建议:') or not request_key):
        raise RecordError('请用新的反馈提交明确选择，并保留本次提交标识')
    if care_only and category!='家长观察': raise RecordError('建议反馈须保存为家长观察')
    guard=video_transcript_guard(obj)
    score=total=None
    if category=='成绩':
        score=float(obj.get('score',''));total=float(obj.get('total',''))
        if not all(math.isfinite(v) for v in [score,total]) or not 0<=score<=total or total<=0: raise ValueError('成绩须在0到满分之间')
        if not subject: raise ValueError('请填写成绩科目')
    # A caller that must save the record together with other changes passes its own open writer transaction.
    with connect() if connection is None else nullcontext(connection) as c:
        if connection is None: c.execute('BEGIN IMMEDIATE')
        names=child_names(c)
        if child not in names: raise ValueError('请选择孩子')
        child=names[child]
        child_id=next(p['id'] for p in profiles(c) if p['name']==child)
        request_hash='';prior=None
        if request_key:
            if obj.get('id'): raise RecordError('更正已有文字记录不能复用新增反馈的提交标识')
            payload={key:value for key,value in obj.items() if key!='request_key'}
            payload['child']=child_id
            request_hash=hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
            prior=c.execute('SELECT id,child,source,request_hash FROM records WHERE request_key=?',(request_key,)).fetchone()
            receipt.update(checked=True,known=prior is not None)
            if prior is not None:
                if prior['request_hash']!=request_hash: raise RecordError('同一提交标识的内容不同，请先核对原提交',409,'request_conflict')
                if c.execute('SELECT 1 FROM revisions WHERE record_id=? LIMIT 1',(prior['id'],)).fetchone():
                    raise RecordError('这条已保存记录后来已更正，请先核对原记录',409,'request_record_changed')
                # 没写来源的新记录按“家长网页记录”保存（见下方 INSERT）；同一提交重试按保存时的同一来源比较，丢回执后读回原记录而不是报“已更正”。
                if names.get(prior['child'])!=child or prior['source']!=(source or '家长网页记录'):
                    raise RecordError('这条已保存反馈的归属或来源后来已更正，请先核对原记录',409,'request_context_changed')
                return record_result(c,prior['id'],True)
        if source.startswith('事项:'): record_task(c,source[len('事项:'):],child)
        if source.startswith('陪伴建议:'):
            notes=care_notes(c)
            if notes['error']: raise RecordError('陪伴建议或提醒状态暂时无法核对，请刷新后重试',409,'care_unverified')
            suggestion=next((item for item in notes['items'] if item['id']==source[len('陪伴建议:'):]),None)
            if suggestion is None: raise ValueError('陪伴建议不存在或暂时无法读取，请刷新后核对')
            if suggestion['child']!=child: raise ValueError('建议反馈只能关联同一个孩子')
        ident=obj.get('id')
        previous=c.execute('SELECT * FROM records WHERE id=?',(int(ident),)).fetchone() if ident else None
        if ident and previous is None: raise ValueError('记录不存在')
        # 错题来源的通用编辑（AC13）：必须带打开时读到的版本，旧页面/缺版本 409 零写，不覆盖别处的当前更正；不能换孩子或来源；
        # 正文变化与专用更正同一规则（识别已更正、回到待核，旧知识点只作历史）。日期/标题/科目等元信息照常可改。
        if previous is not None and previous['source']==family_wrong_review.SOURCE:
            if obj.get('expected_created')!=previous['created']:
                raise RecordError('这条错题已在别处更正过或页面版本过旧，本次未保存；输入仍保留，请重新打开后再改',409,'record_changed')
            if (source or family_wrong_review.SOURCE)!=family_wrong_review.SOURCE:
                raise RecordError('错题不能在这里改来源；请重新打开原记录',409,'wrong_owner_locked')
            source=family_wrong_review.SOURCE
            if note!=(previous['note'] or ''):
                note=family_wrong_review.apply_edits(previous['note'] or '',whole_note=note)
        if previous is not None and previous['followup_kind']=='作业检查':
            raise RecordError('已保存的检查意见保留原记录；请从原作答追加一次复核',409,'review_result_immutable')
        # The parent's explicit task link stays on the record, so a correction cannot carry it to a child the task is not for.
        if previous is not None and previous['linked_task_id']:
            if child!=names.get(previous['child']): record_task(c,previous['linked_task_id'],child)
            if source.startswith('事项:') and source!='事项:'+previous['linked_task_id']:
                raise RecordError(RECORD_TASK_MISMATCH,409,'record_task_mismatch')
        initial_link=clean(obj,'linked_task_id',30) if 'linked_task_id' in obj else ''
        if initial_link:
            if previous is not None or source.startswith('事项:'):
                raise RecordError('已有记录的事项关联请从原记录更正',409,'record_task_link_source')
            record_task(c,initial_link,child)
        family_guided.guard_record_write(c,previous,source)
        if source.startswith('作息记录:') or previous is not None and previous['source'].startswith('作息记录:'):
            owned=dict(child=child,day=day,category=category,subject=subject,title=title,note=note,source=source,
                       assistance=clean(obj,'assistance',30))
            if previous is None or any((names.get(previous[k],previous[k]) if k=='child' else previous[k])!=value for k,value in owned.items()):
                raise RecordError('用时、结果和说明请到“放学后”更正；这里可以补充原件，也可以新增关联观察。',409,'study_record_owned')
        choice=clean(obj,'care_choice',20) if 'care_choice' in obj else previous['care_choice'] if previous else ''
        review_on=clean(obj,'care_review_on',10) if 'care_review_on' in obj else previous['care_review_on'] if previous else ''
        if choice not in CARE_CHOICES: raise RecordError('请选择有效的陪伴安排')
        if previous is not None:
            if choice!=previous['care_choice'] or review_on!=previous['care_review_on']:
                raise RecordError('调整安排请追加一条新反馈；旧记录的明确选择保留不变',409,'care_choice_immutable')
            if previous['care_choice'] and (child!=names.get(previous['child']) or source!=previous['source']):
                raise RecordError('明确选择的孩子和建议来源不能更换',409,'care_choice_immutable')
        if choice:
            if not source.startswith('陪伴建议:') or category!='家长观察': raise RecordError('明确选择只能作为对应建议的家长反馈')
            if not previous and not request_key: raise RecordError('请保留本次反馈的提交标识后重试')
            if choice=='改天回看':
                if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',review_on): raise RecordError('请指定明确的回看日期')
                date=dt.date.fromisoformat(review_on)
                if not previous and date<=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date():
                    raise RecordError('回看日期须晚于今天')
            elif review_on: raise RecordError('只有改天回看才能设置新的回看日期')
        elif review_on: raise RecordError('填写回看日期时须明确选择改天回看')
        related=obj.get('related_record_id',previous['related_record_id'] if previous else None)
        if related is not None and (type(related) is not int or not 0<related<=9223372036854775807):
            raise ValueError('关联记录编号不正确')
        kind=clean(obj,'followup_kind',20) if 'followup_kind' in obj else previous['followup_kind'] if previous else ''
        if kind not in ['', '订正', '复测', '独立复测', '补充观察', '作业检查']: raise ValueError('跟进类型不正确')
        context={}
        for key, choices, limit in [('assistance',ASSISTANCE,20),('practice_relation',PRACTICE_RELATIONS,30),('comparison_note',None,1000)]:
            value=clean(obj,key,limit) if key in obj else previous[key] if previous else ''
            if '\x00' in value or choices is not None and value not in choices: raise ValueError('学习条件字段不正确')
            context[key]=value
        # Text derived from an attached original stays apart from the parent's own note and says whether it was checked.
        transcript=clean(obj,'transcript') if 'transcript' in obj else previous['transcript'] if previous else ''
        transcript_state=clean(obj,'transcript_state',10) if 'transcript_state' in obj else previous['transcript_state'] if previous else ''
        if '\x00' in transcript or transcript_state not in TRANSCRIPT_STATES or bool(transcript)!=bool(transcript_state):
            raise RecordError('转写须标明待核对或已核对；没有转写时两项都留空')
        seen={int(ident)} if ident else set()
        ancestor=related
        parent_task=''
        while ancestor is not None:
            if ancestor in seen: raise ValueError('关联记录不能指向自身或形成循环')
            seen.add(ancestor)
            linked=c.execute('SELECT child,source,linked_task_id,related_record_id FROM records WHERE id=?',(ancestor,)).fetchone()
            if linked is None: raise ValueError('关联记录不存在')
            if linked['child']!=child: raise ValueError('只能关联同一个孩子的记录')
            if ancestor==related:
                parent_task=linked['source'][len('事项:'):] if linked['source'].startswith('事项:') else linked['linked_task_id']
            ancestor=linked['related_record_id']
        if previous is None and kind and parent_task and not initial_link:
            record_task(c,parent_task,child)
            initial_link=parent_task
        if ident and c.execute('SELECT 1 FROM records WHERE related_record_id=? AND child<>?',(int(ident),child)).fetchone():
            raise ValueError('已有该孩子的后续记录，不能更换孩子')
        attachments=obj.get('attachments',json.loads(previous['attachments']) if previous else [])
        if not isinstance(attachments,list) or len(attachments)>20 or any(not isinstance(i,str) or not re.fullmatch(r'[a-f0-9]{32}',i) for i in attachments):
            raise ValueError('附件格式不正确')
        attachments=list(dict.fromkeys(attachments))
        if transcript and not attachments: raise RecordError('转写须保留对应原件；没有原件的文字请写在说明里')
        if care_only and not choice and not note and not attachments: raise RecordError('请填写反馈或保留至少一份原件')
        if any(not c.execute('SELECT 1 FROM uploads WHERE id=?',(i,)).fetchone() for i in attachments):
            raise ValueError('附件不存在，请重新上传')
        family_reading.validate_record_attachments(c,next(p['id'] for p in profiles(c) if p['name']==child),attachments)
        if guard is not None:
            # The proof names the record as GET /api/record/video attributed it, so the correction itself must keep that child, source
            # and original; otherwise reviewed text would be saved under an attribution nobody checked. The facts are then re-read on this
            # writer connection, before any revision or record row is written, with the read-only store's helpers and no second connection.
            if child!=names.get(previous['child']) or (source or '家长网页记录')!=previous['source'] or guard['upload_id'] not in attachments:
                raise RecordError('转写核对依据对应的孩子、来源或原件与本次更正不一致，请刷新后重新核对',409,'video_transcript_guard_mismatch')
            try: family_task_video.guard(SimpleNamespace(**globals()),agent_store(read_only=True),c,guard)
            except family_agent.AgentError as error: raise RecordError(str(error),409,error.code) from None
            except sqlite3.OperationalError: raise RecordError('转写核对依据暂时无法核对，本次更正未保存，请稍后重试',503,'video_transcript_guard_unavailable') from None
        now=dt.datetime.now().isoformat()
        values=(child,day,category,subject,title,note,source or '家长网页记录',score,total,now,json.dumps(attachments),related,kind,context['assistance'],context['practice_relation'],context['comparison_note'],choice,review_on,transcript,transcript_state)
        if ident:
            c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (?,?,?)',(int(ident),json.dumps(dict(previous),ensure_ascii=False),now))
            c.execute('UPDATE records SET child=?,day=?,category=?,subject=?,title=?,note=?,source=?,score=?,total=?,created=?,attachments=?,related_record_id=?,followup_kind=?,assistance=?,practice_relation=?,comparison_note=?,care_choice=?,care_review_on=?,transcript=?,transcript_state=? WHERE id=?',values+(int(ident),))
        else:
            cursor=c.execute('INSERT INTO records (child,day,category,subject,title,note,source,score,total,created,attachments,related_record_id,followup_kind,assistance,practice_relation,comparison_note,care_choice,care_review_on,transcript,transcript_state,request_key,request_hash,linked_task_id,linked_task_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',values+(request_key,request_hash,initial_link,now if initial_link else ''))
            ident=cursor.lastrowid
        return record_result(c,int(ident))

def upload_info(row):
    return dict(id=row['id'],name=row['name'],size=row['size'],mime=row['mime'],url='/upload/'+row['id'])

def record_history(ident):
    """Read prior snapshots by stable record ID; never restore or rewrite a version."""
    if type(ident) is not int or not 0<ident<=9223372036854775807: raise ValueError('记录编号不正确')
    attachment_ids=[]
    fields=['id','child','day','category','subject','title','note','source','score','total','created','related_record_id','followup_kind']
    def invalid_constant(value): raise ValueError('invalid JSON number')
    def decode(value):
        if not isinstance(value,dict) or value.get('id')!=ident or type(value.get('id')) is not int:
            raise ValueError('invalid snapshot')
        if any(not isinstance(value.get(key),str) for key in ['child','day','category','title']): raise ValueError('invalid snapshot')
        for key in ['subject','note','source','created','followup_kind']:
            if key in value and value[key] is not None and not isinstance(value[key],str): raise ValueError('invalid snapshot')
        for key,choices,limit in [('assistance',ASSISTANCE,20),('practice_relation',PRACTICE_RELATIONS,30),('comparison_note',None,1000)]:
            if key in value and (not isinstance(value[key],str) or len(value[key])>limit or '\x00' in value[key] or choices is not None and value[key] not in choices):
                raise ValueError('invalid learning context')
        for key in ['score','total']:
            number=value.get(key)
            if number is not None and (type(number) not in (int,float) or not math.isfinite(number)): raise ValueError('invalid snapshot')
        relation=value.get('related_record_id')
        if relation is not None and (type(relation) is not int or not 0<relation<=9223372036854775807): raise ValueError('invalid snapshot')
        attachments=value.get('attachments',[])
        if isinstance(attachments,str): attachments=json.loads(attachments,parse_constant=invalid_constant)
        if not isinstance(attachments,list) or any(not isinstance(i,str) or not re.fullmatch(r'[a-f0-9]{32}',i) for i in attachments):
            raise ValueError('invalid attachment references')
        result={key:value[key] for key in fields if key in value}
        result.update({key:value.get(key) for key in ['assistance','practice_relation','comparison_note']})
        for key in ['care_choice','care_review_on']:
            if key in value and (not isinstance(value[key],str) or len(value[key])>20): raise ValueError('invalid care choice')
        if value.get('care_choice','') not in CARE_CHOICES: raise ValueError('invalid care choice')
        if value.get('care_choice')=='改天回看':
            date=value.get('care_review_on','')
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',date): raise ValueError('invalid care date')
            dt.date.fromisoformat(date)
        elif value.get('care_review_on'): raise ValueError('invalid care date')
        transcript=value.get('transcript',''); transcript_state=value.get('transcript_state','')
        if not isinstance(transcript,str) or len(transcript)>4000 or '\x00' in transcript or transcript_state not in TRANSCRIPT_STATES or bool(transcript)!=bool(transcript_state):
            raise ValueError('invalid transcript')
        result.update(transcript=transcript,transcript_state=transcript_state)
        # Shown only for versions that carried an explicit task link, so a correction of the link stays traceable.
        for key,limit in [('linked_task_id',30),('linked_task_at',40)]:
            if not isinstance(value.get(key,''),str) or len(value.get(key,''))>limit: raise ValueError('invalid task link')
            if value.get(key): result[key]=value[key]
        result.update({key:value.get(key) for key in ['care_choice','care_review_on']})
        result.update(attachments=attachments,attachments_recorded='attachments' in value)
        for upload in attachments:
            if upload not in attachment_ids: attachment_ids.append(upload)
        return result
    with connect() as c:
        c.execute('BEGIN')
        row=c.execute('SELECT * FROM records WHERE id=?',(ident,)).fetchone()
        if row is None: return None
        current=decode(dict(row));history=[];unreadable=0
        children,owners=profile_state(c)
        profile=next((p for p in children if p['id']==owners.get(current['child'])),None)
        for revision in c.execute('SELECT id,changed,previous FROM revisions WHERE record_id=? ORDER BY id DESC',(ident,)):
            item=dict(id=revision['id'],changed=revision['changed'],previous=None,error='')
            try: item['previous']=decode(json.loads(revision['previous'],parse_constant=invalid_constant))
            except (ValueError,TypeError,OverflowError):
                item['error']='这份旧快照损坏或格式不完整，无法读取；其他版本仍可查看。';unreadable+=1
            history.append(item)
        attachments=[]
        for upload in attachment_ids:
            metadata=c.execute('SELECT * FROM uploads WHERE id=?',(upload,)).fetchone()
            info=dict(id=upload,name='',mime='',size=None,available=False,error='原件元数据缺失，无法核对或打开。')
            if metadata is not None:
                info.update({key:metadata[key] for key in ['name','mime','size']})
                path=DATA/'uploads'/upload
                try:
                    info['available']=not path.is_symlink() and path.is_file() and path.stat().st_size==metadata['size']
                except OSError: pass
                info['error']='' if info['available'] else '原件文件缺失、不可读取或长度不符，请核对备份；原ID已保留。'
            attachments.append(info)
    return dict(record_id=ident,current=current,history=history,attachments=attachments,
                child_context=dict(child_id=profile['id'],name=profile['name']) if profile else None,
                complete=True,unreadable_count=unreadable,
                note='按更正顺序倒序列出这条记录的全部已留存旧版本，损坏项另行标明；旧称呼和时间按当时记录保留，不作为新进展。旧版本缺失的学习条件返回空值，不能由旧的独立复测标签推定实际独立完成。未记录附件字段的旧版本不能据此认定从未有原图；原件可用性仅核对现存元数据、文件和长度，不代表内容已读。')

def container_mime(path, ext):
    """Probe ambiguous containers locally; never follow embedded file/network references."""
    demux='matroska' if ext=='.webm' else 'ogg' if ext=='.ogg' else 'mov'
    try:
        result=subprocess.run(['ffprobe','-v','error','-protocol_whitelist','pipe',
            '-f',demux,'-i','pipe:0','-show_entries','stream=codec_type',
            '-of','json'],input=path.read_bytes(),capture_output=True,check=True,timeout=15)
        streams=json.loads(result.stdout).get('streams',[])
    except FileNotFoundError:
        raise ValueError('此电脑尚未安装ffprobe，暂不能核验音视频；请安装FFmpeg后重试') from None
    except (subprocess.SubprocessError,ValueError,TypeError,AttributeError):
        raise ValueError('音视频文件无法核验，请重新选择完整文件；已保存的资料仍保留') from None
    if not streams or len(streams)>32 or not all(isinstance(s,dict) for s in streams) or not any(s.get('codec_type') in ('audio','video') for s in streams):
        raise ValueError('文件没有可用音视频轨道，或含暂不支持的轨道')
    video=any(s.get('codec_type')=='video' for s in streams)
    if video and ext in ('.m4a','.ogg'):
        raise ValueError('此文件含视频，不能作为纯录音；请使用原视频扩展名')
    return ('video/' if video else 'audio/')+('webm' if ext=='.webm' else 'ogg' if ext=='.ogg' else 'quicktime' if ext=='.mov' and video else 'mp4')

def upload_mime(path, name):
    """Check the extension and signature; never trust the browser's MIME header."""
    ext=Path(name).suffix.lower()
    with path.open('rb') as f: head=f.read(65536)
    mime=None
    if ext in ['.jpg','.jpeg'] and head.startswith(b'\xff\xd8\xff'): mime='image/jpeg'
    elif ext=='.png' and head.startswith(b'\x89PNG\r\n\x1a\n') and head[12:16]==b'IHDR': mime='image/png'
    elif ext=='.webp' and head[:4]==b'RIFF' and head[8:12]==b'WEBP': mime='image/webp'
    elif ext in ['.heic','.heif'] and head[4:8]==b'ftyp' and any(b in head[8:64] for b in [b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1']): mime='image/heif' if ext=='.heif' else 'image/heic'
    elif ext=='.pdf' and head.startswith(b'%PDF-'): mime='application/pdf'
    elif ext=='.doc' and head.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'): mime='application/msword'
    elif ext in ['.docx','.pptx','.xlsx'] and head.startswith(b'PK\x03\x04'):
        try:
            with zipfile.ZipFile(path) as z:
                names=z.namelist()
                expected={'docx':'word/document.xml','pptx':'ppt/presentation.xml','xlsx':'xl/workbook.xml'}[ext[1:]]
                if '[Content_Types].xml' in names and expected in names and not any(n.startswith(('/','\\')) or '..' in n.split('/') or 'vbaproject' in n.lower() for n in names):
                    mime='application/vnd.openxmlformats-officedocument.'+{'docx':'wordprocessingml.document','pptx':'presentationml.presentation','xlsx':'spreadsheetml.sheet'}[ext[1:]]
        except (zipfile.BadZipFile,OSError): pass
    elif ext=='.wav' and head[:4]==b'RIFF' and head[8:12]==b'WAVE': mime='audio/wav'
    elif ext=='.mp3' and (head.startswith(b'ID3') or len(head)>3 and head[0]==255 and head[1]&224==224 and head[1]&6 and head[2]&12!=12): mime='audio/mpeg'
    elif ext in ('.m4a','.mp4','.mov') and head[4:8]==b'ftyp': mime=container_mime(path,ext)
    elif ext=='.webm' and head.startswith(b'\x1a\x45\xdf\xa3') and b'webm' in head[:4096]: mime=container_mime(path,ext)
    elif ext=='.ogg' and head.startswith(b'OggS'): mime=container_mime(path,ext)
    elif ext=='.txt':
        try:
            text=path.read_text(encoding='utf-8-sig')
            if '\x00' not in text and not re.match(r'\s*<(?:!doctype|html|svg|script|iframe|object|embed|\?xml)\b',text,re.I): mime='text/plain; charset=utf-8'
        except UnicodeError: pass
    if not mime: raise ValueError('文件类型不支持或内容与扩展名不符')
    return mime

UPLOAD_KEY=re.compile(r'[A-Za-z0-9_-]{16,64}')

class UploadKeyInvalid(Exception):
    """The upload request key is not 16-64 letters, digits, '-' or '_'; refused before the body is read, nothing stored."""

class UploadKeyConflict(Exception):
    """The upload request key already names another file (other name, size or bytes); nothing of this request is stored."""

def keyed_upload(c,key,name,size,digest):
    """The original an earlier request with this same key stored, when it is the same file; another file under the key is a
    conflict. Only the client's own key identifies a retry: a name or hash alone never makes two selections one original."""
    row=c.execute('SELECT * FROM uploads WHERE request_key=?',(key,)).fetchone()
    if row is None: return None
    try:
        stored=hashlib.sha256()
        with open(DATA/'uploads'/row['id'],'rb') as f:
            for block in iter(lambda:f.read(65536),b''): stored.update(block)
        same=row['name']==name and row['size']==size and stored.hexdigest()==digest
    except OSError: same=False
    if not same: raise UploadKeyConflict()
    return upload_info(row)|dict(sha256=digest,replayed=True)

def save_upload(stream, size, encoded_name, request_key=None):
    """A new original, or with a request key the original that key already stored (same name and bytes) without a second copy."""
    if request_key is not None and not UPLOAD_KEY.fullmatch(request_key): raise UploadKeyInvalid()
    if not 0<size<=MAX_UPLOAD: raise ValueError('每个文件须在20MB以内且不能为空')
    name=unquote(encoded_name,encoding='utf-8',errors='strict').strip()
    if not name or len(name)>200 or '/' in name or '\\' in name or any(ord(c)<32 or ord(c)==127 for c in name):
        raise ValueError('文件名不正确')
    directory=DATA/'uploads';directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    ident=secrets.token_hex(16);target=directory/ident;temporary=None;stored=False
    try:
        with tempfile.NamedTemporaryFile(dir=directory,prefix='.upload-',delete=False) as f:
            temporary=Path(f.name)
            left=size;digest=hashlib.sha256()
            while left:
                block=stream.read(min(left,65536))
                if not block: raise ValueError('文件上传不完整，请重试')
                f.write(block);digest.update(block);left-=len(block)
        mime=upload_mime(temporary,name)
        with connect() as c:
            if request_key is not None:
                same=keyed_upload(c,request_key,name,size,digest.hexdigest())
                if same is not None: return same
            try: c.execute('INSERT INTO uploads (id,name,size,mime,created,request_key) VALUES (?,?,?,?,?,?)',(ident,name,size,mime,dt.datetime.now().isoformat(),request_key))
            except sqlite3.IntegrityError:
                # A concurrent request with the same key stored first: its original, or a refusal for another file.
                if request_key is None: raise
                c.rollback();same=keyed_upload(c,request_key,name,size,digest.hexdigest())
                if same is None: raise
                return same
            os.replace(temporary,target)
            stored=True
        return upload_info(dict(id=ident,name=name,size=size,mime=mime))|dict(sha256=digest.hexdigest(),replayed=False)
    except Exception:
        if stored: target.unlink(missing_ok=True)
        raise
    finally:
        if temporary: temporary.unlink(missing_ok=True)

def manual_task_id(key):
    return 'MANUAL-'+hashlib.sha256(key.encode()).hexdigest()[:20]

def new_task(obj, connection=None):
    child=clean(obj,'child',100)
    title=clean(obj,'title',200)
    if not title: raise ValueError('请填写待办标题')
    key=clean(obj,'request_key',64)
    if key and not re.fullmatch(r'[A-Za-z0-9_-]{16,64}',key): raise ValueError('请保留本次提交标识后重试')
    box=clean(obj,'box',10) or 'inbox'; category=clean(obj,'category',20);advice=clean(obj,'advice',2000)
    if box not in ('inbox','wish'): raise ValueError('请选择收集箱或心愿')
    task=dict(id=manual_task_id(key) if key else 'MANUAL-'+secrets.token_hex(10),child=child,title=title,
              due=clean(obj,'due',200) or '无明确截止',original_status='待跟进',
              source=clean(obj,'source',200) or '家长录入',action=clean(obj,'action'))
    with connect() if connection is None else nullcontext(connection) as c:
        if connection is None: c.execute('BEGIN IMMEDIATE')
        names=child_names(c)
        if child not in names: raise ValueError('请选择孩子')
        task['child']=names[child]
        existing=c.execute('SELECT * FROM manual_tasks WHERE id=?',(task['id'],)).fetchone()
        if existing:
            if not key: raise sqlite3.IntegrityError('Duplicate manual task id')
            creation=c.execute('SELECT current FROM task_focus_history WHERE request_key=?',('new-task-'+key,)).fetchone()
            initial=json.loads(creation['current']) if creation else {}
            if dict(existing)!=task or (initial.get('box'),initial.get('category'),initial.get('next_action'))!=(box,category,advice):
                raise TaskError('这次收集已保存，内容已变化，请先到收集箱核对原事项',409,'task_create_conflict')
            return next(t for t in tasks(c) if t['id']==task['id'])
        if task['source'].startswith('message:'):
            store=agent_store(read_only=True)
            matches=[s for s in store._config(c)['sources'] if task['source'].startswith('message:'+s['id']+':')]
            if not matches: raise TaskError('原消息出处无法核对，请刷新原件后再记作业')
            source=max(matches,key=lambda s:len(s['id']))
            owner=next(p for p in profiles(c) if p['name']==task['child'])
            try:
                store._message_context(c,dict(child_id=owner['id'],source_id=source['id'],
                                              message_id=task['source'][len('message:'+source['id']+':'):]))
            except family_agent.AgentError as error:
                raise TaskError(str(error),error.status,error.code) from None
        c.execute('INSERT INTO manual_tasks (id,child,title,due,original_status,source,action) VALUES (?,?,?,?,?,?,?)',tuple(task.values()))
        if key or any(k in obj for k in ('box','category','advice')):
            family_task_focus.save(SimpleNamespace(**globals()),dict(id=task['id'],version=0,request_key='new-task-'+(key or secrets.token_hex(16)),mode='next',next_action=advice,waiting_for='',review_on='',box=box,category=category,due_on=family_agenda.date(task['due'])),connection=c)
    return task

def task_status(task, update=None):
    original=task['original_status']
    return update or (original if original in (*TASK_STATUSES,'已归档') else '已归档' if '已归档' in original else '待跟进')

def legacy_homework_review_files(c,record):
    if record['followup_kind']=='作业检查': return set()
    match=re.fullmatch(r'家长核对的作业批改参考；完整逐题意见见文字附件。原作答反馈 #([1-9][0-9]*)。',record['note'])
    if match is None: return set()
    # r155 saved no result role; require both product-written markers, never infer it from a filename alone.
    attachments=set(json.loads(record['attachments']))
    return {r['id'] for r in c.execute("SELECT id FROM uploads WHERE name=? AND mime LIKE 'text/plain%'",('作业批改参考-'+match[1]+'.txt',)) if r['id'] in attachments}


def homework_review_outputs(c,record,attachments):
    """An explicit output list, even an empty one, is authoritative; only an unmarked check falls back to its named result TXT."""
    kind=record.get('followup_kind','');parent=record.get('related_record_id')
    explicit=record.get('review_output_ids')
    if kind=='作业检查' and explicit is not None:
        outputs=json.loads(explicit)
        if not isinstance(outputs,list) or any(not isinstance(i,str) or i not in attachments for i in outputs): raise ValueError('invalid result binding')
        return set(outputs)
    if kind=='作业检查' and type(parent) is int and parent>0:
        return {r['id'] for r in c.execute("SELECT id FROM uploads WHERE name=? AND mime LIKE 'text/plain%'",('作业批改参考-'+str(parent)+'.txt',)) if r['id'] in attachments}
    return legacy_homework_review_files(c,record)

def homework_review_result_bindings(c,child,names):
    """A product-written result keeps its role when an ordinary feedback reuses the upload."""
    records=[dict(r) for r in c.execute('SELECT * FROM records ORDER BY id') if names.get(r['child'],r['child'])==child]
    current={r['id']:r for r in records};versions=list(records)
    for revision in c.execute('SELECT record_id,previous FROM revisions ORDER BY id'):
        if revision['record_id'] not in current: continue
        try: previous=json.loads(revision['previous'])
        except (ValueError,TypeError):
            raise family_print.PrintError('原件历史暂时无法核对，请保留原记录后重试','review_source_changed',409) from None
        if not isinstance(previous,dict) or previous.get('id')!=revision['record_id']:
            raise family_print.PrintError('原件历史暂时无法核对，请保留原记录后重试','review_source_changed',409)
        if names.get(previous.get('child'),previous.get('child'))==child: versions.append(previous)
    events=[];known=set();bindings=[]
    for record in versions:
        record=dict(followup_kind='',related_record_id=None,note='')|record
        try:
            attachments=json.loads(record['attachments'])
            outputs=homework_review_outputs(c,record,attachments)
        except (KeyError,ValueError,TypeError):
            raise family_print.PrintError('原件历史暂时无法核对，请保留原记录后重试','review_source_changed',409) from None
        known.update(outputs)
        bindings.append((record,attachments,outputs))
    for record,attachments,outputs in bindings:
        attachments=set(attachments)&known
        if not attachments: continue
        # Current IDs alone are insufficient: a later correction may append the result to an older answer.
        try:
            stamp=dt.datetime.fromisoformat(record['created'])
            if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
        except (KeyError,ValueError,TypeError):
            raise family_print.PrintError('原件历史暂时无法核对，请保留原记录后重试','review_source_changed',409) from None
        events.append((stamp,record['id'],attachments,outputs))
    first={}
    for _,ident,attachments,outputs in sorted(events,key=lambda event:(event[0],event[1])):
        for upload_id in attachments:
            if upload_id in known: first.setdefault(upload_id,ident if upload_id in outputs else None)
    return {upload_id:[ident,current[ident]['created']] for upload_id,ident in first.items() if ident is not None}


def homework_material_context(c,task_id,*,answer=None,listing=False):
    """Current homework's explicit bindings; caller supplies an existing read transaction.
    listing=True only lists one task's own originals read-only for its own child whatever its category (a notice, a form
    to sign, things to bring): the same source/message/upload/child checks. Printing, checking and the parent reference
    keep the homework-only gate; a todo is never treated as homework."""
    if not isinstance(task_id,str) or not task_id or len(task_id)>30:
        raise family_print.PrintError('请从原作业打开资料')
    task=next((t for t in tasks(c) if t['id']==task_id),None)
    if task is None:
        raise family_print.PrintError('作业事项不存在，请刷新后核对','task_missing',404)
    if not listing and task.get('agenda',{}).get('category')!='homework':
        raise family_print.PrintError('请从当前孩子的原作业打开资料','review_source_not_allowed',403)
    names=child_names(c)
    if answer is not None and (names.get(answer['child'],answer['child'])!=task['child']
            or answer['source']!='事项:'+task_id and answer['linked_task_id']!=task_id):
        raise family_print.PrintError('这份作答不属于当前孩子的作业','review_source_not_allowed',403)
    child=next(p for p in profiles(c) if p['name']==task['child'])
    results=homework_review_result_bindings(c,task['child'],names)
    allowed={};bindings=[];record_ids=json.loads(answer['attachments']) if answer is not None else [];report={};school_error=''
    def add(ident,origin,binding=None):
        upload=c.execute('SELECT * FROM uploads WHERE id=?',(ident,)).fetchone()
        if upload is None: return
        try: family_reading.validate_record_attachments(c,child['id'],[ident])
        except family_reading.ReadingError: raise family_print.PrintError('原件已归属另一位孩子','review_source_not_allowed',403) from None
        for other in c.execute("SELECT child,attachments FROM records WHERE attachments<>'[]'"):
            if names.get(other['child'],other['child'])!=task['child'] and ident in json.loads(other['attachments']):
                raise family_print.PrintError('原件已归属另一位孩子','review_source_not_allowed',403)
        if ident in results: origin='review_result';binding=results[ident]
        allowed.setdefault(ident,dict(upload)|dict(origin=origin,review_binding=binding))
    for ident in record_ids: add(ident,'saved_answer')
    if 'report' in {r[1] for r in c.execute('PRAGMA table_info(study_items)')}:
        reported=c.execute('SELECT report FROM study_items WHERE task_id=? AND child_id=?',(task_id,child['id'])).fetchone()
        if reported:
            report=json.loads(reported['report'])
            for ident in report.get('attachments',[]): add(ident,'reported_homework')
    if task['source'].startswith(('Agent建议:','message:')):
        try:
            import family_media
            store=agent_store(read_only=True)
            original=None
            if task['source'].startswith('Agent建议:'):
                original=family_agent._school_origin(store,c,task,child['id'])
                plan=json.loads(original['plan'])
                refs=[dict(zip(('source_id','message_id'),entry['ref'][8:].rsplit(':',1))) for entry in json.loads(original['evidence'])]
                refs.extend(plan.get('school_messages',[]))
            else:
                configured=[s for s in store._config(c)['sources'] if task['source'].startswith('message:'+s['id']+':')]
                if not configured: raise family_agent.AgentError('学校来源无法核对')
                source=max(configured,key=lambda s:len(s['id']))
                refs=[dict(source_id=source['id'],message_id=task['source'][len('message:'+source['id']+':'):])]
            linked=set();members=[]
            # A verified same-affair member (school_same_as, same child, its own saved school_same_task) adds its own
            # originals under its own canonical anchors and the same message/upload/child checks; each keeps its owner.
            if original is not None:
                for member in tasks(c):
                    if member.get('school_same_as')!=task_id or member['child']!=task['child'] or not member['source'].startswith('Agent建议:'): continue
                    try:
                        member_origin=family_agent._school_origin(store,c,member,child['id']);member_plan=json.loads(member_origin['plan'])
                    except (family_agent.AgentError,ValueError,TypeError,KeyError): continue
                    if (member_plan.get('school_same_task') or {}).get('task_id')!=task_id: continue
                    members.append((member['id'],member_origin,[dict(zip(('source_id','message_id'),e['ref'][8:].rsplit(':',1))) for e in json.loads(member_origin['evidence'])]
                                    +list(member_plan.get('school_messages',[]))))
            for owner,origin_row,ref_list in [(task_id,original,refs)]+members:
             for ref in ref_list:
                if not isinstance(ref,dict) or not {'source_id','message_id'}<=set(ref): raise family_agent.AgentError('学校来源不完整')
                key=(ref['source_id'],ref['message_id'])
                if key in linked: continue
                linked.add(key)
                source,message=store._message_context(c,dict(child_id=child['id'],source_id=key[0],message_id=key[1]))
                family_media._authorized(store,c,source,message)
                ids=[r['upload_id'] for r in c.execute('SELECT upload_id FROM agent_message_attachments WHERE source_id=? AND message_id=? ORDER BY upload_id',key)]
                scoped=family_agent.school_original_upload_ids(store,c,origin_row,'message:'+key[0]+':'+key[1],ids) if origin_row is not None else None
                if scoped is not None: ids=scoped
                bindings.append([source,message,ids])
                for ident in ids:
                    store._message_upload(c,child['id'],ident);add(ident,'school')
                    if owner!=task_id and ident in allowed: allowed[ident].setdefault('owner_task_id',owner)
        except (family_agent.AgentError,family_print.MediaError,family_reading.ReadingError,ValueError,TypeError,KeyError):
            # Saved answer/report still work when their independent school binding is unavailable.
            allowed={ident:value for ident,value in allowed.items() if value['origin']!='school'}
            bindings=[];school_error='学校原件出处当前无法核对；已关联的作答或手工资料仍可使用，可回原消息核对后重试。'
    related=list(c.execute("SELECT id,child,source,linked_task_id,created,attachments,followup_kind,note FROM records WHERE source=? OR linked_task_id=? ORDER BY id",('事项:'+task_id,task_id)))
    if answer is None:
        # A check also retains its real teacher inputs: ordinary records establish their identity first.
        related.sort(key=lambda r:bool(r['followup_kind']=='作业检查' or legacy_homework_review_files(c,r)))
    for other in related:
        if answer is not None and other['id']==answer['id'] or names.get(other['child'],other['child'])!=task['child']: continue
        legacy=legacy_homework_review_files(c,other)
        for ident in json.loads(other['attachments']):
            upload=c.execute('SELECT mime FROM uploads WHERE id=?',(ident,)).fetchone()
            origin='review_result' if (other['followup_kind']=='作业检查' or ident in legacy) and upload is not None and upload['mime'].startswith('text/plain') else 'same_task'
            add(ident,origin,[other['id'],other['created']])
            if ident in legacy and ident not in results: allowed[ident].update(origin='review_result',review_binding=[other['id'],other['created']])
    return dict(task=task,child_id=child['id'],allowed=allowed,report=report,school=bindings,school_error=school_error)

def homework_answer_record(row,task_id):
    """Original answers only; an explicit link preserves ordinary provenance."""
    if row is None or row['related_record_id'] or row['followup_kind'] or row['source']=='错题照片核对':
        return False
    source=row['source']
    return source=='事项:'+task_id or (not source.startswith('事项:') and row['linked_task_id']==task_id)

def homework_review_context(c,task_id,record_id,expected_created=None):
    """Only this saved answer, reported homework and explicitly bound school originals."""
    if not isinstance(task_id,str) or not task_id or len(task_id)>30:
        raise family_print.PrintError('请从原作业打开已保存的作答')
    if type(record_id) is not int or not 0<record_id<=9223372036854775807:
        raise family_print.PrintError('请从原作业打开已保存的作答')
    row=c.execute('SELECT * FROM records WHERE id=?',(record_id,)).fetchone()
    if row is None:
        raise family_print.PrintError('这份作答不属于当前孩子的作业','review_source_not_allowed',403)
    if expected_created is not None and (not isinstance(expected_created,str) or expected_created!=row['created']):
        raise family_print.PrintError('原作答已更正，请重新打开后检查','review_source_changed',409)
    if not homework_answer_record(row,task_id) or legacy_homework_review_files(c,row):
        raise family_print.PrintError('请从当前作业打开原作答；检查意见、错题和订正保留为后续记录','review_source_not_allowed',403)
    material=homework_material_context(c,task_id,answer=row)
    task=material['task']
    context=dict(task=dict(id=task['id'],child=task['child'],source=task['source'],action=task['action']),
                 child_id=material['child_id'],record_id=record_id,created=row['created'],record_ids=json.loads(row['attachments']),answer_note=row['note'],report=material['report'],school=material['school'])
    if row['source']!='事项:'+task_id:
        context['record_task_link']=[row['linked_task_id'],row['linked_task_at']]
    fingerprint=hashlib.sha256(json.dumps(context,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return dict(task=task,record=dict(row),allowed=material['allowed'],context_sha256=fingerprint,school_error=material['school_error'])

PRINT_BASIS_CHANGED='这项作业的要求或归属已更新，尚未打印；已选文件、参考文字和原打印编号保留。请关闭后重新打开，对照新版再核对两项'
PRINT_BASIS_REQUIRED='这次打印请求没有带上当前作业的核对依据，尚未新建打印；原打印编号保留。请刷新或重新打开后对照当前要求核对两项，并到打印页查看原打印进展'

def homework_print_basis_given(obj):
    """Only a well-formed basis read with the materials may queue; anything else may at most read a complete receipt back."""
    return isinstance(obj.get('confirmed_basis'),str) and re.fullmatch(r'[a-f0-9]{64}',obj['confirmed_basis']) is not None

def homework_print_basis(c,task):
    """What both print checks were made against: this child's same task, its saved requirement, school source and open state.
    Due dates and ordinary feedback stay out; it is not part of the queued jobs' source snapshot, so original-number retries keep their fingerprints."""
    update=c.execute('SELECT status FROM task_updates WHERE id=?',(task['id'],)).fetchone()
    basis={k:task.get(k) for k in ('id','child','source','title','action')}|dict(category=task.get('agenda',{}).get('category'),
        closed=task_status(task,update['status'] if update else None) in TASK_CLOSED)
    return hashlib.sha256(json.dumps(basis,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def homework_print_sources(obj,*,pair=False,connection=None,expected=None,freeze=False):
    """Scope selected originals; a server-only snapshot also guards preparation and the enqueue transaction."""
    questions=family_print.question_sources(obj.get('question_sources') if 'question_sources' in obj else [obj.get('question_source')])
    sources=list(questions)
    guide=obj.get('guide_source') if pair else None
    if guide is not None: sources=sources+[guide]
    try:
        with connect_read_only() if connection is None else nullcontext(connection) as c:
            if connection is None: c.execute('BEGIN')
            def task_basis(task):
                return {k:task.get(k) for k in ('id','child','source','title','action')}|dict(category=task.get('agenda',{}).get('category'))
            if expected is not None:
                current=next((t for t in tasks(c) if t['id']==obj.get('task_id')),None)
                if current is None or task_basis(current)!=expected['context']['task']:
                    raise family_print.PrintError('作业归属或来源已变化，请重新打开核对','review_source_changed',409)
            context=homework_material_context(c,obj.get('task_id'))
            # A page that read the basis must still match it here: before any preparation and again in each queue transaction.
            if pair and homework_print_basis_given(obj) and obj['confirmed_basis']!=homework_print_basis(c,context['task']):
                raise family_print.PrintError(PRINT_BASIS_CHANGED,'print_basis_changed',409)
            for source in sources:
                if (not isinstance(source,dict) or set(source)!={'type','id'} or source.get('type')!='upload'
                        or not isinstance(source.get('id'),str) or source['id'] not in context['allowed']
                        or context['allowed'][source['id']]['origin']=='review_result'):
                    raise family_print.PrintError('请选择当前作业已关联的原件；检查意见不能当题目或教师参考','review_source_not_allowed',403)
            if freeze or expected is not None:
                selected={source['id'] for source in sources};files=[];hashes={}
                base=Path(DATA).resolve()/'uploads'
                for source in sources:
                    value=context['allowed'][source['id']];path=base/family_print._id(source['id'])
                    if base.is_symlink() or path.is_symlink() or path.resolve().parent!=base:
                        raise family_print.PrintError('原件路径不正确')
                    body=family_print._read_file(path,family_print.MAX_SOURCE)
                    if len(body)!=value['size']:
                        raise family_print.PrintError('原件大小已变化，请重新上传','review_source_changed',409)
                    hashes[source['id']]=hashlib.sha256(body).hexdigest()
                    files.append({k:value[k] for k in ('id','name','size','mime','created','origin','review_binding')}
                                 |dict(source_sha256=hashes[source['id']]))
                names=child_names(c)
                bindings=[dict(r) for r in c.execute(
                    'SELECT id,child,source,linked_task_id,linked_task_at,created,attachments,related_record_id,followup_kind FROM records WHERE source=? OR linked_task_id=? ORDER BY id',
                    ('事项:'+obj['task_id'],obj['task_id']))
                    if names.get(r['child'],r['child'])==context['task']['child'] and selected.intersection(json.loads(r['attachments']))]
                guide_text=obj.get('guide_text','') if pair and guide is None else ''
                if not isinstance(guide_text,str): raise family_print.PrintError('参考文字不正确')
                basis=dict(task=task_basis(context['task']),child_id=context['child_id'],question_sources=questions,
                    guide_source=guide,guide_text_sha256=hashlib.sha256(guide_text.encode()).hexdigest(),files=files,records=bindings,
                    report=context['report'] if any(f['origin']=='reported_homework' for f in files) else {},
                    school=context['school'] if any(f['origin']=='school' for f in files) else [])
                digest=hashlib.sha256(json.dumps(basis,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                if expected is not None and digest!=expected['context_sha256']:
                    raise family_print.PrintError('原件、来源或记录版本已变化，请重新打开核对','review_source_changed',409)
    except sqlite3.OperationalError:
        raise family_print.PrintError('作业资料暂时无法读取；请用原编号核对打印进展后重试','storage_unavailable',503) from None
    if freeze: return dict(task=context['task'],context=basis,context_sha256=digest,source_sha256=hashes)
    return context['task']

def homework_saved_review(task_id,record_id):
    """Parent-only preview of this saved result; no migration, model or record write."""
    if not isinstance(task_id,str) or not task_id or len(task_id)>30 or type(record_id) is not int or not 0<record_id<=9223372036854775807:
        raise family_print.PrintError('请从原作业打开已保存的检查')
    with connect_read_only() as c:
        c.execute('BEGIN')
        row=c.execute('SELECT * FROM records WHERE id=?',(record_id,)).fetchone()
        if row is None: raise family_print.PrintError('已保存检查不存在','not_found',404)
        legacy=legacy_homework_review_files(c,row)
        original=row['related_record_id'] if row['followup_kind']=='作业检查' else int(re.search(r'#([1-9][0-9]*)。$',row['note'])[1]) if legacy else None
        if original is None: raise family_print.PrintError('这条记录不是已保存的检查','review_source_not_allowed',403)
        context=homework_review_context(c,task_id,original)
        names=child_names(c)
        if names.get(row['child'],row['child'])!=context['task']['child'] or row['source']!='事项:'+task_id and row['linked_task_id']!=task_id:
            raise family_print.PrintError('这份检查不属于当前孩子的作业','review_source_not_allowed',403)
        attachments=set(json.loads(row['attachments']))
        results=[(ident,value) for ident,value in context['allowed'].items() if ident in attachments
                 and value['name']=='作业批改参考-'+str(original)+'.txt' and value['mime'].startswith('text/plain')
                 and value['origin']=='review_result' and value['review_binding']==[record_id,row['created']]]
        if len(results)!=1: raise family_print.PrintError('本次检查文字原件无法唯一核对，请下载原件查看')
        ident,value=results[0];base=Path(DATA).resolve()/'uploads';path=base/family_print._id(ident)
        if base.is_symlink() or path.is_symlink() or path.resolve().parent!=base:
            raise family_print.PrintError('原件路径不正确')
        body=family_print._read_file(path,family_print.MAX_SOURCE)
        if len(body)!=value['size']: raise family_print.PrintError('原件大小已变化，请核对原件','review_source_changed',409)
        parsed=family_print.review_text(body,saved=True)
        return dict(task_id=task_id,record_id=record_id,created=row['created'],original_record_id=original,**parsed)

def homework_saved_states(task_id,record_id):
    """A default reopen continues the newest saved same-scope checklist's labels only, never its text, answers or grades."""
    try:
        with connect_read_only() as c:
            checks=[]
            for row in c.execute("SELECT * FROM records WHERE followup_kind='作业检查' AND related_record_id=? AND source=? ORDER BY id DESC",(record_id,'事项:'+task_id)).fetchall():
                # The result bindings' own rule: a check without output (an explicit empty list stays empty beside a same-named
                # teacher input) has nothing to continue; one that declares or attaches an output, or cannot be read, must verify.
                try: bare=not homework_review_outputs(c,dict(row),json.loads(row['attachments']))
                except (KeyError,ValueError,TypeError): bare=False
                if not bare: checks.append(row['id'])
        for ident in checks:
            # A newer check that cannot be verified may be this scope; refuse before the model rather than show a gap-free result.
            try: saved=homework_saved_review(task_id,ident);state=saved.get('continuation')
            except (family_print.PrintError,OSError,ValueError):
                raise family_print.PrintError('此前保存的检查无法核对，本次未调用模型；原件保留，可下载核对或稍后重试','saved_review_unverifiable',409) from None
            if state is not None: yield state,saved['text']
    except sqlite3.OperationalError:
        raise family_print.PrintError('此前保存的检查暂时无法读取，本次未调用模型；请稍后重试','storage_unavailable',503) from None

def homework_saved_pending(task_id,record_id,scope):
    for state,text in homework_saved_states(task_id,record_id):
        if state['scope_sha256']==scope: return family_print.review_pending(state,text)
    return []

def homework_batch_inventory(materials):
    if len(materials['question_documents'])!=len(materials['question_sources']) or materials['images']:
        raise family_print.PrintError('文字题号分批只用于完整可读的TXT或纯文字Word；照片/PDF仍按所选页检查')
    layouts=[]
    rows,unresolved=family_llm._source_question_inventory(materials['question_documents'],limit=100,layouts=layouts)
    if not rows or unresolved:
        raise family_print.PrintError(family_llm._source_inventory_location(materials['question_documents'],layouts)+'原卷有无法唯一核对的题号或范围，暂不能自动文字分批；完整原件保留')
    catalog=[{key:row[key] for key in ('label','document','line')} for row in rows]
    digest=hashlib.sha256(json.dumps(dict(source=materials['scope_fingerprint'],questions=catalog),ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return catalog,digest

def homework_batch_validate(materials,batch):
    batch=family_print.review_batch(batch);catalog,digest=homework_batch_inventory(materials)
    labels=[q['label'] for q in catalog if q['label'] in batch['labels']]
    if digest!=batch['inventory_sha256']:
        raise family_print.PrintError('原卷或题号已变化，请重新读取题号；本次未调用模型','review_source_changed',409)
    if labels!=batch['labels']:
        raise family_print.PrintError('所选题号须唯一对应原卷并保持原顺序')
    return catalog

def homework_batch_progress(task_id,record_id,scope,digest,catalog):
    states={};allowed={q['label'] for q in catalog}
    for state,text in reversed(list(homework_saved_states(task_id,record_id))):
        if state['scope_sha256']!=scope: continue
        if 'batch' in state and state['batch']['inventory_sha256']!=digest: continue
        pending=set(family_print.review_pending(state,text))
        for label in state.get('known_labels',state['pending_labels']):
            if label in allowed: states[label]='unknown' if label in pending else 'reviewed'
    return states

def homework_review_catalog(obj):
    if not isinstance(obj,dict) or set(obj)-{'purpose','task_id','record_id','expected_created','question_sources','reference_sources','previous_sources'} or 'expected_created' not in obj:
        raise family_print.PrintError('请从原作答读取文字题号')
    with connect() as c: context=homework_review_context(c,obj.get('task_id'),obj.get('record_id'),obj['expected_created'])
    materials=family_print.PrintStore.review_sources(DATA,obj.get('question_sources'),obj.get('reference_sources',[]),context['allowed'],previous_sources=obj.get('previous_sources',[]))
    ids=list(dict.fromkeys(s['id'] for s in materials['question_sources']+materials['reference_sources']+materials['previous_sources']))
    basis=dict(record_id=obj['record_id'],created=context['record']['created'],photo_ids=[i for i in ids if i in json.loads(context['record']['attachments'])],question_sources=materials['question_sources'],reference_sources=materials['reference_sources'],material_sha256=materials['fingerprint'],context_sha256=context['context_sha256'])
    if materials['previous_sources']: basis['previous_sources']=materials['previous_sources']
    with connect() as c: scope=guard_homework_review(c,obj['task_id'],basis,ids)
    catalog,digest=homework_batch_inventory(materials)
    states=homework_batch_progress(obj['task_id'],obj['record_id'],scope,digest,catalog)
    questions=[q|dict(state=states.get(q['label'],'unchecked')) for q in catalog]
    next_labels=[q['label'] for q in questions if q['state']=='unchecked'][:25] or [q['label'] for q in questions if q['state']=='unknown'][:25]
    return dict(inventory_sha256=digest,questions=questions,next_labels=next_labels,scope_sha256=scope,created=context['record']['created'])

def homework_review_basis(obj):
    """Structural validation is separate from the save transaction's live source checks."""
    required={'record_id','created','photo_ids','question_sources','reference_sources','material_sha256','context_sha256'}
    if not isinstance(obj,dict) or not required<=set(obj) or set(obj)-required-{'previous_sources','question_batch'}:
        raise RecordError('批改所依据的原件格式不正确，请重新核对',400,'review_basis_invalid')
    if (type(obj['record_id']) is not int or not 0<obj['record_id']<=9223372036854775807
            or not isinstance(obj['created'],str) or not obj['created'] or len(obj['created'])>40
            or any(not isinstance(obj[key],str) or not re.fullmatch('[a-f0-9]{64}',obj[key]) for key in ('material_sha256','context_sha256'))
            or not isinstance(obj['photo_ids'],list) or len(obj['photo_ids'])>10
            or any(not isinstance(i,str) or not re.fullmatch('[a-f0-9]{32}',i) for i in obj['photo_ids'])
            or len(set(obj['photo_ids']))!=len(obj['photo_ids'])):
        raise RecordError('批改所依据的原件格式不正确，请重新核对',400,'review_basis_invalid')
    questions=obj['question_sources'];references=obj['reference_sources'];previous=obj.get('previous_sources',[])
    if (not isinstance(questions,list) or not questions or not isinstance(references,list) or len(questions)+len(references)>8
            or not isinstance(previous,list) or len(previous)>2 or len(questions)+len(references)+len(previous)>10):
        raise RecordError('批改所依据的原件格式不正确，请重新核对',400,'review_basis_invalid')
    seen={}
    for role,source in [('question',s) for s in questions]+[('reference',s) for s in references]+[('previous',s) for s in previous]:
        if (not isinstance(source,dict) or set(source) not in ({'type','id'},{'type','id','pages'}) or source.get('type')!='upload'
                or not isinstance(source.get('id'),str) or not re.fullmatch('[a-f0-9]{32}',source['id'])):
            raise RecordError('批改所依据的原件格式不正确，请重新核对',400,'review_basis_invalid')
        if 'pages' in source and (not isinstance(source['pages'],list) or not 1<=len(source['pages'])<=8
                or any(type(p) is not int or not 1<=p<=200 for p in source['pages']) or len(set(source['pages']))!=len(source['pages'])):
            raise RecordError('批改所依据的原件页码不正确，请重新核对',400,'review_basis_invalid')
        if role=='previous' and 'pages' in source:
            raise RecordError('上一轮检查只能引用完整TXT文字',400,'review_basis_invalid')
        # The live save check also proves a reused ID is a PDF; structurally only disjoint paper/teacher pages may share it.
        try: family_print.PrintStore.review_reuse(seen,source['id'],role,source)
        except family_print.PrintError: raise RecordError('批改所依据的原件重复或归属不正确',400,'review_basis_invalid') from None
    if not set(obj['photo_ids'])<=set(seen):
        raise RecordError('批改所依据的原件重复或归属不正确',400,'review_basis_invalid')
    if 'question_batch' in obj: family_print.review_batch(obj['question_batch'])
    return obj

def guard_homework_review(c,task_id,basis,attachments):
    try:
        context=homework_review_context(c,task_id,basis['record_id'],basis['created'])
        ids=[s['id'] for s in basis['question_sources']+basis['reference_sources']+basis.get('previous_sources',[])]
        record_ids=json.loads(context['record']['attachments'])
        if not {s['id'] for s in basis['question_sources']}&set(record_ids): raise ValueError()
        if set(basis['photo_ids'])!={ident for ident in ids if ident in record_ids} or not set(ids)<=set(attachments): raise ValueError()
        # No second database connection, PDF probe, conversion or model inside the save transaction.
        materials=family_print.PrintStore.review_sources(DATA,basis['question_sources'],basis['reference_sources'],context['allowed'],previous_sources=basis.get('previous_sources',[]),render=False,question_batch=basis.get('question_batch'))
        if 'question_batch' in basis: homework_batch_validate(materials,basis['question_batch'])
        if materials['fingerprint']!=basis['material_sha256'] or context['context_sha256']!=basis['context_sha256']: raise ValueError()
        return hashlib.sha256((materials['scope_fingerprint']+context['context_sha256']).encode()).hexdigest()
    except (ValueError,KeyError,TypeError,OSError,family_reading.ReadingError):
        raise RecordError('原作答、题目或参考已变化；批改依据需要重新核对，本次反馈未保存',409,'review_basis_changed') from None

def homework_review_draft(obj):
    if not isinstance(obj,dict) or set(obj)-{'purpose','task_id','record_id','expected_created','question_sources','reference_sources','previous_sources','review_instruction','previous_text','previous_continuation','question_batch'}:
        raise family_print.PrintError('请只提供这次作答的题目与教师参考')
    if 'expected_created' not in obj: raise family_print.PrintError('请保留原作答版本后重试')
    instruction=clean(obj,'review_instruction',1000);previous_text=clean(obj,'previous_text',12000)
    continuation=family_print.review_continuation(obj['previous_continuation']) if obj.get('previous_continuation') is not None else None
    with connect() as c:
        context=homework_review_context(c,obj.get('task_id'),obj.get('record_id'),obj['expected_created'])
    batch=family_print.review_batch(obj['question_batch']) if 'question_batch' in obj else None
    materials=family_print.PrintStore.review_sources(DATA,obj.get('question_sources'),obj.get('reference_sources',[]),context['allowed'],previous_sources=obj.get('previous_sources',[]),previous_text=previous_text,question_batch=batch)
    if batch: catalog=homework_batch_validate(materials,batch)
    # One PDF split into paper and teacher pages is still one original and one photo ID.
    ids=list(dict.fromkeys(source['id'] for source in materials['question_sources']+materials['reference_sources']+materials['previous_sources']))
    basis=dict(record_id=obj['record_id'],created=context['record']['created'],
               photo_ids=[ident for ident in ids if ident in json.loads(context['record']['attachments'])],
               question_sources=materials['question_sources'],reference_sources=materials['reference_sources'],
               material_sha256=materials['fingerprint'],context_sha256=context['context_sha256'])
    if materials['previous_sources']: basis['previous_sources']=materials['previous_sources']
    if batch: basis['question_batch']=batch
    with connect() as c: scope=guard_homework_review(c,obj['task_id'],basis,ids)
    snapshots=[(ident,value) for ident,value in materials['previous_continuations'] if value['scope_sha256']==scope]
    if continuation is not None and continuation['scope_sha256']==scope: pending=family_print.review_pending(continuation,previous_text)
    elif snapshots: pending=max(snapshots,key=lambda entry:entry[0])[1]['pending_labels']
    else: pending=homework_saved_pending(obj['task_id'],obj['record_id'],scope)
    if batch:
        states=homework_batch_progress(obj['task_id'],obj['record_id'],scope,batch['inventory_sha256'],catalog)
        pending=[label for label in batch['labels'] if label in pending or states.get(label)=='unknown']
    draft=family_llm.homework_reference_draft(materials['images'],data_path=DATA,timeout=120,review=True,
        question_documents=materials['question_documents'],
        reference_images=materials['reference_images'],reference_documents=materials['documents'],
        image_labels=materials['image_labels'],reference_labels=materials['reference_labels'],program_coverage=materials['coverage'],
        previous_documents=materials['previous_documents'],previous_text=previous_text,review_instruction=instruction,
        task_action=context['task']['action'],answer_note=context['record']['note'],pending_labels=pending,selected_labels=batch['labels'] if batch else ())
    with connect() as c: guard_homework_review(c,obj['task_id'],basis,ids)
    draft['continuation']=dict(scope_sha256=scope,pending_labels=[q['label'] for q in draft['questions'] if q['judgment']=='unknown'],
        known_labels=[q['label'] for q in draft['questions']],text_sha256=family_print.review_text_sha256(draft['text']))
    if batch:
        summary='文字分批：原件保留，共明确读到%d个题号；本批检查%d题，另外%d题未在本批检查。各批保留在同一原作答下，不表示整卷已完成。'%(len(catalog),len(batch['labels']),len(catalog)-len(batch['labels']))
        draft['coverage']+='\n'+summary;draft['text']+='\n\n'+summary
        if len(draft['text'])>12000: raise family_print.PrintError('本批检查文字超过保存上限，请减少所选题号；原件和原草稿保留')
        draft['continuation'].update(batch=batch,text_sha256=family_print.review_text_sha256(draft['text']))
        family_print.review_continuation(draft['continuation'])
        draft['batch']=dict(total=len(catalog),selected_labels=batch['labels'],inventory_sha256=batch['inventory_sha256'])
    return dict(draft=draft,question_sha256=materials['fingerprint'],review_basis=basis)

def save_task(obj, connection=None):
    ident=clean(obj,'id',30);status=clean(obj,'status',30);note=clean(obj,'note')
    if status not in TASK_STATUSES: raise TaskError('状态不正确')
    if status in ('已完成',*TASK_DISMISSED) and not note: raise TaskError('请补充完成依据或不参加、无需处理的原因')
    expected=clean(obj,'expected_updated',100) if 'expected_updated' in obj else None
    with connect() if connection is None else nullcontext(connection) as c:
        if connection is None: c.execute('BEGIN IMMEDIATE')
        task=next((t for t in tasks(c) if t['id']==ident),None)
        if task is None: raise TaskError('事项不存在，请刷新',404,'task_missing')
        previous=c.execute('SELECT * FROM task_updates WHERE id=?',(ident,)).fetchone()
        if not (previous and previous['status']==status and previous['note']==note):
            if expected is not None and expected!=(previous['updated'] if previous else ''):
                raise TaskError('事项已在别处更新，请刷新核对；本次选择尚未保存',409,'task_conflict')
            if previous and not c.execute('SELECT 1 FROM task_history WHERE task_id=?',(ident,)).fetchone():
                c.execute('INSERT INTO task_history (task_id,status,note,updated) VALUES (?,?,?,?)',tuple(previous))
            values=(ident,status,note,dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat())
            if status in TASK_CLOSED or task_status(task,previous['status'] if previous else None) in TASK_DISMISSED:
                family_study.task_changed(c,ident,dt.datetime.fromisoformat(values[3]))
            c.execute('INSERT INTO task_history (task_id,status,note,updated) VALUES (?,?,?,?)',values)
            c.execute('INSERT OR REPLACE INTO task_updates VALUES (?,?,?,?)',values)
        task['update']=dict(c.execute('SELECT * FROM task_updates WHERE id=?',(ident,)).fetchone())
        task['history']=[dict(r) for r in c.execute('SELECT * FROM task_history WHERE task_id=? ORDER BY id DESC',(ident,))]
    return task

def save_task_feedback(obj):
    """Feedback on an existing task is one ordinary record (source='事项:<id>'); completion changes only when asked."""
    task_id=clean(obj,'task_id',30);child=clean(obj,'child',100)
    basis=obj.get('review_basis')
    material_basis=isinstance(basis,dict) and 'material_sha256' in basis
    if material_basis: homework_review_basis(basis)
    if basis is not None and not material_basis and (not isinstance(basis,dict) or set(basis)!={'record_id','created','photo_ids'}
        or type(basis['record_id']) is not int or not 0<basis['record_id']<=9223372036854775807 or not isinstance(basis['created'],str)
        or not basis['created'] or len(basis['created'])>40 or not isinstance(basis['photo_ids'],list)
        or not 1<=len(basis['photo_ids'])<=family_llm.MAX_HOMEWORK_REVIEW_IMAGES
        or any(not isinstance(i,str) or not re.fullmatch(r'[a-f0-9]{32}',i) for i in basis['photo_ids'])
        or len(set(basis['photo_ids']))!=len(basis['photo_ids'])):
        raise RecordError('批改所依据的原作答格式不正确，请重新核对',400,'review_basis_invalid')
    complete=obj.get('complete',False)
    if type(complete) is not bool: raise RecordError('请明确选择是否确认本次任务完成')
    ident=obj.get('record_id')
    if ident is not None and (type(ident) is not int or not 0<ident<=9223372036854775807): raise RecordError('反馈记录编号不正确')
    request_key=clean(obj,'request_key',128)
    if ident is None and not request_key: raise RecordError('请保留本次反馈的提交标识后重试')
    completion_note=clean(obj,'completion_note')
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        task=next((t for t in tasks(c) if t['id']==task_id),None)
        if task is None: raise TaskError('事项不存在，请刷新',404,'task_missing')
        names=child_names(c);source='事项:'+task_id
        if names.get(child)!=task['child']:
            raise RecordError('关联事项不存在或孩子归属不一致，请从原事项重新打开',409,'record_task_mismatch')
        previous=c.execute('SELECT * FROM records WHERE id=?',(ident,)).fetchone() if ident is not None else None
        if ident is not None and (previous is None or previous['source']!=source or names.get(previous['child'])!=task['child']):
            raise RecordError('这条反馈不属于当前事项，请从原事项重新打开',409,'feedback_task_mismatch')
        if previous is not None and previous['followup_kind']=='作业检查':
            raise RecordError('已保存的检查意见保留原记录；请从原作答追加一次复核',409,'review_result_immutable')
        # A retry keeps the title saved the first time, so a task retitled in between is not a different submission.
        titled=previous or (c.execute('SELECT title,followup_kind,subject FROM records WHERE request_key=?',(request_key,)).fetchone() if request_key else None)
        record=dict(child=child,source=source,title=titled['title'] if titled else ('反馈：'+task['title'])[:200])
        if basis is not None: record['review_basis']=basis  # Include the basis in the retry fingerprint.
        # A receipt from an older version retains its original payload hash and ordinary record role.
        if material_basis and previous is None and (titled is None or titled['followup_kind']=='作业检查'):
            record.update(related_record_id=basis['record_id'],followup_kind='作业检查',comparison_note=clean(obj,'comparison_note',1000))
        for key,limit in [('day',10),('category',20),('subject',80),('note',4000),('transcript',4000),('transcript_state',10),('assistance',30)]:
            record[key]=clean(obj,key,limit) if key in obj or previous is None else previous[key]
        if previous is None and 'subject' not in obj:
            # New feedback names no subject of its own: it is filed where the task's own card files it (parent correction,
            # then saved subject, then own words). A retry keeps the subject saved the first time, like its title.
            record['subject']=titled['subject'] if titled else task_subject(task)
        record['category']=record['category'] or '学习进展'
        if record['category'] not in ('学习进展','家长观察'): raise RecordError('任务反馈只能保存为学习进展或家长观察')
        saved=json.loads(previous['attachments']) if previous else []
        attachments=obj.get('attachments',saved)
        if not isinstance(attachments,list) or any(not isinstance(i,str) for i in attachments): raise RecordError('附件格式不正确')
        if set(saved)-set(attachments):
            raise RecordError('更正不能移除已保存的原件；确需移除请到记录中更正',400,'feedback_original_required')
        record['attachments']=attachments=list(dict.fromkeys(attachments))
        if not (record['note'] or record['transcript'] or attachments):
            raise RecordError('请录音、拍照或写一句说明后再保存',400,'feedback_empty')
        for row in c.execute("SELECT child,attachments FROM records WHERE attachments<>'[]'"):
            if names.get(row['child'],row['child'])!=task['child'] and set(json.loads(row['attachments']))&set(attachments):
                raise RecordError('该原件已关联另一位孩子的记录，请为这个孩子重新上传',409,'feedback_media_other_child')
        def check_review_basis():
            if material_basis: guard_homework_review(c,task_id,basis,attachments)
            original=c.execute('SELECT child,source,linked_task_id,created,attachments FROM records WHERE id=?',(basis['record_id'],)).fetchone()
            if (original is None or names.get(original['child'])!=task['child']
                or original['source']!=source and original['linked_task_id']!=task_id
                or original['created']!=basis['created']
                or not set(basis['photo_ids']).issubset(json.loads(original['attachments']))
                or not set(basis['photo_ids']).issubset(attachments)):
                raise RecordError('原作答已在别处更正；批改依据需要重新核对，本次反馈未保存',409,'review_basis_changed')
        output_ids=None
        if material_basis and previous is None and titled is None:
            # Freeze the newly written result IDs before inserting the check that also retains its true inputs.
            check_review_basis()
            original=c.execute('SELECT * FROM records WHERE id=?',(basis['record_id'],)).fetchone()
            inputs=homework_material_context(c,task_id,answer=original)['allowed']
            result_name='作业批改参考-'+str(basis['record_id'])+'.txt'
            output_ids=[i for i in attachments if i not in inputs and c.execute(
                "SELECT 1 FROM uploads WHERE id=? AND name=? AND mime LIKE 'text/plain%'",(i,result_name)).fetchone()]
            scope=guard_homework_review(c,task_id,basis,attachments)
            for output_id in output_ids:
                parsed=family_print.review_text(family_print._read_file(Path(DATA)/'uploads'/output_id,family_print.MAX_SOURCE),saved=True)
                if 'continuation' in parsed and parsed['continuation']['scope_sha256']!=scope:
                    raise RecordError('检查待补题号不属于本次原件范围；本次反馈未保存',409,'review_basis_changed')
                if 'question_batch' in basis and parsed.get('continuation',{}).get('batch')!=basis['question_batch']:
                    raise RecordError('保存检查的文字分批与本批依据不同；本次反馈未保存',409,'review_basis_changed')
        if previous is not None and all(record[k]==(saved if k=='attachments' else previous[k]) for k in record if k not in ('child','source','title','review_basis')):
            # The same correction again (for example after a lost reply) changes nothing and is not a conflict.
            if request_key: raise RecordError('更正已有文字记录不能复用新增反馈的提交标识')
            result=record_result(c,ident,True);key_replay=True
        else:
            if previous is not None and clean(obj,'expected_created',40)!=previous['created']:
                raise RecordError('这条反馈已在别处更正，请刷新核对；本次更正尚未保存',409,'feedback_conflict')
            if previous is not None:
                # Validate the old answer before this ordinary correction changes its own version.
                if basis is not None: check_review_basis()
                record['id']=ident
            # The explicit completion choice is part of the submission, so one key cannot later carry a different choice.
            else: record.update(request_key=request_key,completion=dict(complete=complete,note=completion_note))
            result=_save_record(record,False,{},c);key_replay=result['replayed']
        if basis is not None and previous is None and not key_replay:
            if output_ids is not None:
                c.execute('UPDATE records SET review_output_ids=? WHERE id=?',(json.dumps(output_ids),result['record_id']))
            check_review_basis()
        changed=False
        if complete and not key_replay:
            update=c.execute('SELECT status FROM task_updates WHERE id=?',(task_id,)).fetchone()
            if task_status(task,update['status'] if update else None)!='已完成':
                if 'expected_updated' not in obj: raise TaskError('请刷新事项后再确认完成；本次反馈尚未保存',409,'task_conflict')
                save_task(dict(id=task_id,status='已完成',note=completion_note or TASK_CHECK_NOTE,expected_updated=obj['expected_updated']),connection=c)
                changed=True
        row=c.execute('SELECT * FROM records WHERE id=?',(result['record_id'],)).fetchone()
        feedback={k:row[k] for k in ['day','category','subject','note','transcript','transcript_state','assistance','created','related_record_id','followup_kind','comparison_note']}
        feedback.update(record_id=row['id'],task_id=task_id,child=task['child'],attachments=[upload_info(c.execute('SELECT * FROM uploads WHERE id=?',(i,)).fetchone()) for i in json.loads(row['attachments'])])
        task_feedback_projection(c,task,names)
    return result|dict(feedback=feedback,task=task,completion_changed=changed)

def task_subject(task):
    """The one saved subject of a task's new feedback, read from the subjects its card already shows. A joint item keeps
    all of them on one record (数学·科学); an unknown subject or an item of no course (综合, 回执) stays empty, never guessed."""
    agenda=task.get('agenda') or {}
    subject='·'.join(agenda.get('subjects') or []) if agenda.get('subject_state')=='known' else ''
    return subject if len(subject)<=80 else ''

def task_feedback_projection(c,task,names):
    """The task as returned after feedback or an explicit record link: its status history and both kinds of attached records."""
    task_id=task['id'];update=c.execute('SELECT * FROM task_updates WHERE id=?',(task_id,)).fetchone()
    task['update']=dict(update) if update else None
    task['history']=[dict(r) for r in c.execute('SELECT * FROM task_history WHERE task_id=? ORDER BY id DESC',(task_id,))]
    task['feedback_ids']=[r['id'] for r in c.execute('SELECT id,child FROM records WHERE source=? ORDER BY id DESC',('事项:'+task_id,)) if names.get(r['child'])==task['child']]
    # Records saved elsewhere and attached by the parent keep their own source, so they are listed apart from the task's own feedback.
    task['linked_record_ids']=[r['id'] for r in c.execute('SELECT id,child FROM records WHERE linked_task_id=? ORDER BY id DESC',(task_id,)) if names.get(r['child'])==task['child']]
    # The list line is read again here because the task was read before this save; the row then shows what is now saved.
    progress=task_progress(c,task,names,{p['name']:p['id'] for p in profiles(c)})
    if progress: task['progress']=progress
    else: task.pop('progress',None)
    return task

def attach_retry_views(c,records,children):
    """One short read-only view of each saved new-question attempt, the same for the web and Mac lists; the record is unchanged."""
    import family_taxonomy
    views=family_taxonomy.retry_views(c,records,{p['name']:p['id'] for p in children})
    for r in records:
        if r['id'] in views: r['retry']=views[r['id']]

def _task_progress_from_rows(c,rows,source,profile_ids,tables):
    import family_taxonomy
    if not rows: return None
    wrong=[r for r in rows if family_taxonomy.WRONG_SOURCE in (r['source'] or '')]
    out=dict(feedback=sum((r['source'] or '')==source for r in rows),wrong=len(wrong),wrong_ids=[r['id'] for r in wrong],clues=0,retries=0,history=0)
    if 'topic_diagnoses' not in tables: return out
    for r in wrong:
        child_id=profile_ids.get(r['child'])
        if child_id is None: continue
        for b in record_topic_basis(c,r,child_id,tables):
            if not b['current']: out['history']+=1;continue
            out['clues']+=1
            # Only an independent new attempt counts; not_new, parent_check and not_independent are saved but are not one.
            out['retries']+=sum((a.get('stored_outcome') or a['outcome']) in ('independent_correct','independent_wrong') for a in b['retries'])  # an overlaid saved attempt, result now pending, is still one attempt
    return out

def task_progress_map(c,task_list,names,profile_ids):
    """Batched single-pass equivalent of task_progress across a task list; avoids N full-table scans on records."""
    if not task_list: return {}
    wanted={t['id'] for t in task_list}
    buckets={}
    for r in c.execute("SELECT id,child,day,subject,title,note,source,attachments,created,linked_task_id FROM records WHERE source LIKE '事项:%' OR linked_task_id<>'' ORDER BY id"):
        src=r['source'] or ''
        tid=src[3:] if src.startswith('事项:') else (r['linked_task_id'] or '')
        if tid in wanted: buckets.setdefault(tid,[]).append(r)
    if not buckets: return {}
    tables=topic_tables(c)
    out={}
    for task in task_list:
        tid=task['id']
        rows=[r for r in buckets.get(tid,()) if names.get(r['child'])==task['child']]
        if rows:
            prog=_task_progress_from_rows(c,rows,'事项:'+tid,profile_ids,tables)
            if prog: out[tid]=prog
    return out

def task_progress(c,task,names,profile_ids):
    """Read-only progress of one task from what is already saved for it and its child: its own feedback, explicitly linked
    wrong records and their current-basis topic clues and new attempts. Nothing is written, settled or created; missing topic
    tables give no clue, and a diagnosis of an earlier basis is history, never current progress. No saved record gives None."""
    task_id=task['id'];source='事项:'+task_id
    rows=[r for r in c.execute('SELECT id,child,day,subject,title,note,source,attachments,created,linked_task_id FROM records WHERE source=? OR linked_task_id=? ORDER BY id',(source,task_id))
          if names.get(r['child'])==task['child'] and ((r['source'] or '')==source or not (r['source'] or '').startswith('事项:') and r['linked_task_id']==task_id)]
    if not rows: return None
    return _task_progress_from_rows(c,rows,source,profile_ids,topic_tables(c))

def link_record_task(obj, connection=None):
    """The parent attaches an already saved record to an existing task of the same child; the record itself is not rewritten."""
    if not isinstance(obj,dict) or set(obj)-{'record_id','child','task_id','expected_linked_at'}: raise RecordError('关联字段不正确')
    ident=obj.get('record_id')
    if type(ident) is not int or not 0<ident<=9223372036854775807: raise RecordError('记录编号不正确')
    # An empty task removes the link, so a missing one must not be read as that choice.
    if not isinstance(obj.get('task_id'),str) or not isinstance(obj.get('expected_linked_at',''),str): raise RecordError('请选择要关联的事项')
    task_id=clean(obj,'task_id',30);child=clean(obj,'child',100)
    with connect() if connection is None else nullcontext(connection) as c:
        if connection is None: c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM records WHERE id=?',(ident,)).fetchone()
        if row is None: raise RecordError('记录不存在，请刷新',404,'record_missing')
        names=child_names(c);owner=names.get(row['child'])
        task=record_task(c,task_id,owner,TaskError('事项不存在，请刷新',404,'task_missing')) if task_id else None
        if owner is None or names.get(child)!=owner: raise RecordError(RECORD_TASK_MISMATCH,409,'record_task_mismatch')
        if row['source'].startswith('事项:'):
            raise RecordError('这条记录本来就是事项反馈，所属事项以它的来源为准',409,'record_task_link_source')
        previous=dict(task_id=row['linked_task_id'],linked_at=row['linked_task_at'])
        changed=previous['task_id']!=task_id;linked_at=previous['linked_at']
        if changed:
            # linked_task_at is the version of the parent's link decision and is kept when the link is removed, so an old
            # request cannot pass as a first link and hang the record back on a task the parent took it off.
            if previous['linked_at'] and clean(obj,'expected_linked_at',40)!=previous['linked_at']:
                raise RecordError('这条记录的事项关联已在别处更改，现有状态保留不变；确需更正请刷新核对后重试',409,'record_task_link_conflict')
            now=dt.datetime.now().isoformat();linked_at=now
            # Keep the pre-link basis too: the record may already support a confirmed judgment.
            c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (?,?,?)',(ident,json.dumps(dict(row),ensure_ascii=False),now))
            c.execute('UPDATE records SET linked_task_id=?,linked_task_at=? WHERE id=?',(task_id,linked_at,ident))
        link=dict(record_id=ident,task_id=task_id,child=owner,linked_at=linked_at,
                  previous_task_id=previous['task_id'] if changed else '',previous_linked_at=previous['linked_at'] if changed else '')
        # The task the record left is returned too, so its row stops counting the record without reloading the whole list.
        left=next((t for t in tasks(c) if t['id']==previous['task_id'] and t['child']==owner),None) if changed and previous['task_id'] else None
        return record_result(c,ident,not changed)|dict(changed=changed,link=link,task=task_feedback_projection(c,task,names) if task else None)|(
            dict(previous_task=task_feedback_projection(c,left,names)) if left else {})

def create_record_task(obj):
    """The parent writes a new task for a saved record that hangs on no task; the task and the link are saved together or not at all."""
    if not isinstance(obj,dict) or set(obj)-{'record_id','child','expected_linked_at','task'}: raise RecordError('关联字段不正确')
    ident=obj.get('record_id');draft=obj.get('task')
    if type(ident) is not int or not 0<ident<=9223372036854775807: raise RecordError('记录编号不正确')
    # Only what the parent wrote becomes the task: the child, dates and wording are never read from the record.
    if not isinstance(draft,dict) or set(draft)-{'request_key','title','category','due','action','advice'} or any(not isinstance(v,str) for v in draft.values()):
        raise RecordError('新事项字段不正确')
    key=draft.get('request_key','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{16,64}',key): raise RecordError('请保留本次提交标识后重试')
    child=clean(obj,'child',100);task_id=manual_task_id(key)
    request_hash=hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM records WHERE id=?',(ident,)).fetchone()
        if row is None: raise RecordError('记录不存在，请刷新',404,'record_missing')
        names=child_names(c);owner=names.get(row['child'])
        if owner is None or names.get(child)!=owner: raise RecordError(RECORD_TASK_MISMATCH,409,'record_task_mismatch')
        if row['source'].startswith('事项:'):
            raise RecordError('这条记录本来就是事项反馈，所属事项以它的来源为准',409,'record_task_link_source')
        replayed=c.execute('SELECT 1 FROM manual_tasks WHERE id=?',(task_id,)).fetchone() is not None
        if not replayed and row['linked_task_id']:
            raise RecordError('这条记录已关联事项；确需另建事项，请先解除原关联',409,'record_task_create_linked')
        try: new_task(dict(draft,child=child),connection=c)
        except (TaskError,family_task_focus.FocusError): raise
        except ValueError as e: raise RecordError(str(e)) from None
        # A repeated request only reports the task it made. Once the parent has taken the record off or moved it, the old
        # request must not hang it back, and the same key cannot attach another record to a task that already exists.
        receipt=c.execute('SELECT * FROM record_task_creations WHERE task_id=?',(task_id,)).fetchone()
        if replayed and (not receipt or receipt['record_id']!=ident or receipt['request_hash']!=request_hash or
                         row['linked_task_id']!=task_id or row['linked_task_at']!=receipt['linked_at']):
            raise RecordError('这次新建已保存过；这条记录的事项关联随后已在别处更改，现有状态保留不变，请刷新核对',409,'record_task_link_conflict')
        link=dict(record_id=ident,child=child,task_id=task_id)|({'expected_linked_at':obj['expected_linked_at']} if 'expected_linked_at' in obj else {})
        # A refusal or failure here also undoes the task inserted above.
        result=link_record_task(link,connection=c)|dict(created=not replayed)
        if not replayed:
            c.execute('INSERT INTO record_task_creations VALUES (?,?,?,?)',(task_id,ident,request_hash,result['link']['linked_at']))
        return result

def material_images(ids):
    if not isinstance(ids,list) or len(ids)>3 or any(not isinstance(i,str) or not re.fullmatch('[a-f0-9]{32}',i) for i in ids):
        raise ValueError('每次最多整理3张图片')
    images=[]
    with connect() as c:
        for ident in dict.fromkeys(ids):
            row=c.execute('SELECT * FROM uploads WHERE id=?',(ident,)).fetchone()
            if row is None: raise ValueError('原件不存在，请先上传')
            if row['mime'] not in ['image/jpeg','image/png','image/webp']:
                raise ValueError('目前可整理文字及JPG、PNG、WebP图片；其他原件可保存并手动记录')
            p=DATA/'uploads'/ident
            if p.is_symlink(): raise ValueError('原件无法读取')
            images.append(dict(mime=row['mime'],data=p.read_bytes()))
    return images

def timetable_uploads(c,child_id,ids):
    if not isinstance(ids,list) or len(ids)>3 or any(not isinstance(i,str) or not re.fullmatch('[a-f0-9]{32}',i) for i in ids) or len(set(ids))!=len(ids): raise ValueError('课表最多关联三份已保存原件')
    family_reading.validate_record_attachments(c,child_id,ids)
    for ident in ids:
        row=c.execute('SELECT size FROM uploads WHERE id=?',(ident,)).fetchone();p=DATA/'uploads'/ident
        if row is None or p.parent.is_symlink() or p.is_symlink() or not p.is_file() or p.stat().st_size!=row['size']: raise ValueError('课表原件不可读取，请重新上传')

def timetable_draft(obj):
    if set(obj)-{'child_id','text','attachments'}: raise ValueError('课表识别字段不正确')
    child=next((p for p in profiles() if p['id']==clean(obj,'child_id',100)),None)
    if child is None: raise ValueError('请选择孩子')
    ids=obj.get('attachments',[])
    with connect() as c: timetable_uploads(c,child['id'],ids)
    draft=family_llm.extract_draft(clean(obj,'text',6000),material_images(ids),target_child=child['name'],data_path=DATA,timetable=True)
    return dict(draft=draft,child_id=child['id'])

def draft_from_material(obj):
    child=next((p for p in profiles() if p['id']==clean(obj,'child_id',100)),None)
    if child is None: raise ValueError('请先选择孩子，再整理草稿')
    draft=family_llm.extract_draft(clean(obj,'text',6000),material_images(obj.get('attachments',[])),
                                   target_child=child['name'],data_path=DATA)
    return dict(draft=draft,child_id=child['id'],child_name=child['name'])

def reading_feedback(obj):
    task=next((t for t in reading_store().snapshot()['tasks'] if t['id']==obj.get('id') and t['child_id']==obj.get('child_id')),None)
    if task is None: raise ValueError('阅读任务不存在，请刷新')
    if type(obj.get('version')) is not int or obj['version']!=task['version']:
        raise family_reading.ReadingError('作品或约定已更新，请刷新后再获取反馈',status=409)
    with connect() as c:
        image_ids=[i for i in task['attachments'] if (r:=c.execute('SELECT mime FROM uploads WHERE id=?',(i,)).fetchone()) and r['mime'] in ['image/jpeg','image/png','image/webp']]
    if len(image_ids)>3: raise ValueError('本次作品超过3张可读图片，请先选出重点并修改作品')
    agreement={key:task[key] for key in ['book','edition','scope','method','criteria']}
    result=family_llm.reading_feedback(agreement,task['work_text'],material_images(image_ids),clean(obj,'excerpt',4000),data_path=DATA)
    return dict(feedback=result,version=task['version'])

def calendar_text_range(text,today):
    """Only common explicit date phrases; the chosen range is returned to the parent."""
    ranges=[]; remaining=text
    if re.search(r'(最近|过去|近)(一|1)周',remaining):
        ranges.append((today-dt.timedelta(days=6),today));remaining=re.sub(r'(最近|过去|近)(一|1)周',' ',remaining)
    def add_date(match):
        value=dt.date.fromisoformat(match.group(0));ranges.append((value,value));return ' '
    remaining=re.sub(r'[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}',add_date,remaining)
    def add_chinese(match):
        year,month,day=match.groups();value=dt.date(int(year) if year else today.year,int(month),int(day))
        ranges.append((value,value));return ' '
    remaining=re.sub(r'(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]?',add_chinese,remaining)
    for phrase,offset in [('大后天',3),('后天',2),('明天',1),('今天',0),('昨天',-1),('前天',-2)]:
        if phrase in remaining:
            value=today+dt.timedelta(days=offset);ranges.append((value,value));remaining=remaining.replace(phrase,' ')
    monday=today-dt.timedelta(days=today.weekday())
    def add_week(match):
        prefix,weekday=match.groups()
        if not prefix and not weekday:return match.group(0)
        start=monday+dt.timedelta(weeks={'上上':-2,'上':-1,'下':1,'下下':2}.get(prefix,0))
        if weekday=='末': start+=dt.timedelta(days=5);end=start+dt.timedelta(days=1)
        elif weekday:
            start+=dt.timedelta(days='一二三四五六日'.index('日' if weekday=='天' else weekday));end=start
        else: end=start+dt.timedelta(days=6)
        ranges.append((start,end));return ' '
    remaining=re.sub(r'(?:(上上|下下|上|下|本|这)个?)?(?:周|星期)([一二三四五六日天末])?',add_week,remaining)
    if re.search(r'\d{4}/\d+/\d+|\d+月|月底|月初|下个月|下月|明年|下星期几|周几|(?:最近|过去|近)[两二三四五六七八九十\d]+周',remaining):
        raise ValueError('这句里的日期还不能明确，请选择查询日期范围或写成 YYYY-MM-DD')
    if not ranges:return None
    return min(start for start,end in ranges),max(end for start,end in ranges)

def is_calendar_question(question):
    return any(word in question for word in ['日历','日程','安排','课表','上课','什么课','空闲','做什么','要做','干什么','带什么'])

def calendar_query_range(question,start=None,end=None,now=None):
    today=(now or dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))).date()
    explicit=start is not None or end is not None
    if explicit:
        first=dt.date.fromisoformat(family_calendar._day(start));last=dt.date.fromisoformat(family_calendar._day(end))
        defaulted=False
    else:
        inferred=calendar_text_range(question,today) if is_calendar_question(question) else None
        first,last=inferred if inferred else (today-dt.timedelta(days=today.weekday()),today+dt.timedelta(days=6-today.weekday()))
        defaulted=inferred is None
    if not 0<=(last-first).days<31: raise ValueError('请选择按先后排列的1至31天（含首尾）')
    return dict(start=first.isoformat(),end=last.isoformat(),defaulted=defaulted)

def query_evidence(child,question,start=None,end=None,now=None):
    """Local bounded retrieval. Never obtains the household snapshot or attachment bytes."""
    today=now or dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    date_range=calendar_query_range(question,start,end,now=today)
    calendar_intent=is_calendar_question(question)
    selected=[];shortened=set()
    words=set(re.findall(r'[a-z0-9]+',question.lower()))
    for segment in re.findall(r'[\u3400-\u9fff]+',question):
        words.update(segment[i:i+2] for i in range(len(segment)-1))
    def keyword_rank(body):
        return sum(1 for word in words if word in body.lower())
    wanted_states={state for state in ('已完成',*TASK_DISMISSED) if state in question}
    if '无需处理' in question: wanted_states.add('不适用')
    if '已搁置' in question: wanted_states.update(TASK_DISMISSED)
    task_intent=bool(wanted_states) or any(word in question for word in [
        '待办','下一步','等待','以后再说','回看事项','做什么','要做','截止','本周','事项','未完成','没完成','待处理','待跟进','日程'])
    reading_intent=any(word in question for word in ['阅读','读书','书目','作品','印章','奖励','兑现','兑换','书架','成就','营灯','读完'])
    balance_intent=any(word in question for word in ['印章','余额','几枚','多少枚','成就','营灯'])
    redemption_intent=any(word in question for word in ['兑现','兑换','待兑现'])
    def clipped(value,limit=700):
        value='' if value is None else str(value)
        if len(value)>limit:
            shortened.add('字段');return value[:limit]+'…（字段已截断）'
        return value
    def record_item(row):
        parent=None
        if row.get('related_record_id'):
            parent=c.execute('SELECT title FROM records WHERE id=? AND child=?',(row['related_record_id'],child)).fetchone()
        relation=parent['title'] if parent else '关联原记录未找到（资料缺口）' if row.get('related_record_id') else '未关联'
        detail='；'.join(k+'：'+clipped(v) for k,v in [
            ('类别',row.get('category')),('科目',row.get('subject')),
            ('实得分',row.get('score') if row.get('score') is not None else '未记录'),
            ('满分',row.get('total') if row.get('total') is not None else '未记录'),
            ('关联原记录',relation),('跟进类型',row.get('followup_kind') or '未记录'),
            ('帮助情况',row.get('assistance') or '未记录（不能推定独立）'),
            ('与直接关联记录的材料关系',row.get('practice_relation') or '未记录（不能推定可比较）'),
            ('可比较条件说明',row.get('comparison_note') or '未记录'),
            ('建议明确选择',row.get('care_choice') or '未记录（自由文字不自动改变安排）'),
            ('明确改天日期',row.get('care_review_on') or '未指定；愿意尝试不表示已完成'),
            ('来源',row.get('source')),('原记录说明',row.get('note'))])
        return dict(id='record:'+str(row['id']),kind='record',target_id=row['id'],
                    title=clipped(row['title'],200),child=child,day=row['day'],detail=detail)
    with connect() as c:
        c.execute('BEGIN')
        names=child_names(c)
        if child not in names: raise ValueError('请选择当前档案中的孩子')
        child=names[child]
        children=profiles(c);calendar_child=next(p['id'] for p in children if p['name']==child)
        try:
            calendar=family_calendar.Store(connect,lambda:children,DATA,initialize=False).snapshot(date_range['start'],date_range['end'])
        except (OSError,ValueError,sqlite3.Error,TypeError):
            calendar=dict(events=[],timetables=[],source_error='日历资料读取失败，不能判断这段时间有哪些安排')
        calendar_events=[e for e in calendar['events'] if calendar_child in e['child_ids']]
        calendar_tables=[t for t in calendar['timetables'] if t['child_id']==calendar_child]
        total_records=c.execute('SELECT count(*) FROM records WHERE child=?',(child,)).fetchone()[0]
        rows=[dict(r) for r in c.execute('SELECT id,child,day,category,subject,title,note,source,score,total,related_record_id,followup_kind,assistance,practice_relation,comparison_note,care_choice,care_review_on FROM records WHERE child=? ORDER BY day DESC,id DESC LIMIT 200',(child,))]
        task_rows=[t for t in tasks(c) if t['child']==child]
        task_lookup={t['id']:t for t in task_rows}
        total_tasks=len(task_rows)
        updates={}
        for offset in range(0,len(task_rows),500):
            batch=task_rows[offset:offset+500];marks=','.join('?' for _ in batch)
            updates.update({r['id']:dict(r) for r in c.execute('SELECT * FROM task_updates WHERE id IN ('+marks+')',tuple(t['id'] for t in batch))})
        task_states={t['id']:task_status(t,updates[t['id']]['status'] if t['id'] in updates else None) for t in task_rows}
        unfinished={ident for ident,status in task_states.items() if status not in TASK_CLOSED}
        task_ranks={}
        for t in task_rows:
            update=updates.get(t['id'],{});status=task_states[t['id']]
            preferred=2 if task_intent and (status in wanted_states if wanted_states else t['id'] in unfinished) else 0
            urgent=0;due_order=0;updated=0
            # Interpret only an explicit ISO date. "本周" and other free text stay unknown.
            if task_intent and t['id'] in unfinished and re.fullmatch(r'\d{4}-\d{2}-\d{2}',t['due']):
                try:
                    due=dt.date.fromisoformat(t['due']);delta=(due-today.date()).days
                    urgent=3 if delta<0 else 2 if delta<=6-today.weekday() else 1
                    due_order=-due.toordinal()
                except ValueError: pass
            try:
                changed=dt.datetime.fromisoformat(update.get('updated',''))
                if changed.tzinfo is None: changed=changed.replace(tzinfo=today.tzinfo)
                updated=changed.timestamp()
            except (ValueError,OverflowError,OSError): pass
            text=' '.join(str(t.get(k,'') or '') for k in ['title','action','source','due'])+' '+str(update.get('note',''))+' '+json.dumps(t['focus'],ensure_ascii=False)+' '+{'next':'下一步','waiting':'等待中','later':'以后再说'}[t['focus']['mode']]
            task_ranks[t['id']]=(preferred,urgent,keyword_rank(text),due_order,updated)
        # Apply current-state and due-date priorities before the candidate limit.
        task_rows.sort(key=lambda t:task_ranks[t['id']],reverse=True)
        task_rows=task_rows[:200]
        care=care_notes(c);care_rows=[i for i in care['items'] if i['child']==child]
        groups={'record':[record_item(r) for r in rows],'task':[],'care':[],'calendar':[]}
        for kind,entries in [('calendar',calendar_events),('timetable',calendar_tables)]:
            for row in entries:
                if kind=='calendar':
                    repeat_text={'none':'单次','daily':'每日','weekly':'每周','weekends':'每个周末','monthly':'每月'}[row['repeat']]
                    if row.get('repeat_days'): repeat_text+='：'+'、'.join('周'+'一二三四五六日'[d-1] if row['repeat']=='weekly' else str(d)+'日' for d in row['repeat_days'])
                    detail='；'.join(label+'：'+clipped(value) for label,value in [
                        ('安排状态',{'confirmed':'已确定，不代表已参加或完成','tentative':'暂定，尚未确认','cancelled':'已取消','completed':'家长已确认完成'}[row['status']]),
                        ('开始',row['start_time'] or '未填钟点'),('结束',row['end_time'] or '未填钟点'),
                        ('地点',row['location'] or '未填写'),('要求',row['note']),('来源',row['source'] or '家长手动安排'),
                        ('重复',repeat_text+'；当前日期为这一次发生日')])
                    linked=task_lookup.get(row['task_id']) if row['task_id'] else None
                    if linked: detail+='；家庭当前事项决定：'+task_status(linked,updates.get(linked['id'],{}).get('status'))+'；保留学校原安排不代表家庭参加'
                else:
                    detail='课次：'+clipped('；'.join(s['slot']+' '+s['title'] for s in row['sessions']))+'；仅有节次，未提供对应钟点，不能据此判断空闲；说明：'+clipped(row['note'])+'；来源：'+clipped(row['source'])
                digest=hashlib.sha256(json.dumps([kind,row['id'],row['day']]).encode()).hexdigest()[:32]
                groups['calendar'].append(dict(id=kind+':'+digest,kind=kind,target_id=row['id'],title=clipped(row['title'],200),child=child,day=row['day'],detail=detail))
        for t in task_rows:
            update=updates.get(t['id']) or {}
            detail='；'.join(k+'：'+clipped(v) for k,v in [
                ('截止描述',t['due']),('当前状态',task_states[t['id']]),
                ('当前反馈',update.get('note','尚无反馈')),('反馈时间',update.get('updated','')),
                ('原始状态',t['original_status']),('来源',t['source']),('原建议动作',t['action']),
                ('家庭跟进安排',{'next':'下一步可推进','waiting':'等待条件，不应说成现在即可执行','later':'以后再说，不应当成今天必须执行'}[t['focus']['mode']]),
                ('家长明确的下一步',t['focus']['next_action'] or '未单独填写'),('等待对象或条件',t['focus']['waiting_for'] or '未填写'),
                ('家庭回看日期',t['focus']['review_on'] or '未约定'),('安排含义','回看日期不是学校截止时间；这些安排不表示完成')])
            groups['task'].append(dict(id='task:'+t['id'],kind='task',target_id=t['id'],
                title=clipped(t['title'],200),child=child,day=clipped(t['due'],200),detail=detail))
        for item in care_rows:
            review_status=item['review_status']
            review=('家长暂不考虑，已停止推荐，仅供回顾' if review_status=='declined' else
                    '已延期，尚未到回看日期，不是当前需执行的建议' if review_status=='deferred' and item['review_on']>today.date().isoformat() else
                    '延期回看日期已到，仅待回看，不代表已执行' if review_status=='deferred' else
                    '家长明确愿意试试，仍按原日期回看；不表示已执行或已有成效' if review_status=='accepted' else
                    '未确认停推或延期，是否采纳或执行须核对家长反馈')
            detail='；'.join(k+'：'+clipped(v) for k,v in [
                ('主题',item['topic']),('依据',item['evidence']),('原建议动作',item['action']),('回看状态',review),
                ('明确选择',item['care_choice'] or '未记录'),('选择记录ID',item['choice_record_id'] or '未记录'),
                ('回看日期',item['review_on']),('有效至',item['expires_on']),
                ('当前有效性','已过期，仅供回顾' if item['expires_on']<today.date().isoformat() else '有效期内仍须遵守回看状态，不表示当前待执行')])
            groups['care'].append(dict(id='care:'+item['id'],kind='care',target_id=item['id'],
                title=clipped(item['title'],200),child=child,day=item['review_on'],detail=detail))
        # Query only the selected stable child ID and current reading fields. Do not
        # load the full reading snapshot, history, upload names or attachment bytes.
        child_ids=[p['id'] for p in profiles(c) if p['name']==child]
        reading_total=redemption_total=0;reading_rows=[];redemption_rows=[]
        reading_tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('reading_tasks','reading_awards','reading_redemptions')")}
        reading_ready=len(child_ids)==1 and len(reading_tables)==3
        if reading_ready:
            child_id=child_ids[0]
            reading_total=c.execute('SELECT count(*) FROM reading_tasks WHERE child_id=?',(child_id,)).fetchone()[0]
            redemption_total=c.execute('SELECT count(*) FROM reading_redemptions WHERE child_id=?',(child_id,)).fetchone()[0]
            reading_rows=[dict(r) for r in c.execute('''SELECT t.id,t.book,t.edition,t.scope,t.method,t.criteria,t.state,
                t.work_text,t.parent_note,t.planned_on,t.updated,t.stamps,a.amount,a.status AS award_status,a.reason AS award_reason
                FROM reading_tasks t LEFT JOIN reading_awards a ON a.task_id=t.id AND a.child_id=t.child_id
                WHERE t.child_id=? ORDER BY t.updated DESC,t.id DESC LIMIT 200''',(child_id,))]
            redemption_rows=[dict(r) for r in c.execute('''SELECT id,state,reward,cost,planned_on,note,correction_note,updated
                FROM reading_redemptions WHERE child_id=? ORDER BY updated DESC,id DESC LIMIT 200''',(child_id,))]
            groups.update(reading=[],reading_balance=[],reading_redemption=[])
            for r in reading_rows:
                detail='；'.join(k+'：'+clipped(v,limit) for k,v,limit in [
                    ('当前状态',r['state'],20),('约定印章',r['stamps'],10),('奖项状态',r['award_status'] or '尚未发放',20),
                    ('奖项数量',r['amount'] if r['amount'] is not None else '尚未发放',10),
                    ('奖项更正原因',r['award_reason'] or '无',100),('家长当前反馈',r['parent_note'] or '未记录',150),
                    ('作品文字',r['work_text'] or '没有文字；可能另有原件，本次未读取',260),
                    ('安排日期',r['planned_on'] or '未约定',20),('书籍版本',r['edition'] or '未注明',40),
                    ('阅读范围',r['scope'] or '尚未约定',100),('表达方式',r['method'] or '尚未约定',40),
                    ('完成条件',r['criteria'] or '尚未约定',100)])
                groups['reading'].append(dict(id='reading:'+r['id'],kind='reading',target_id=r['id'],
                    title=clipped(r['book'] or '尚未确定书名的阅读草案',200),child=child,day=r['updated'][:10],detail=detail))
            for r in redemption_rows:
                detail='；'.join(k+'：'+clipped(v,500) for k,v in [
                    ('当前兑现状态',r['state']),('使用印章',r['cost']),('约定日期',r['planned_on'] or '未约定'),
                    ('当前依据',r['note']),('兑现更正说明',r['correction_note'] or '无')])
                groups['reading_redemption'].append(dict(id='reading_redemption:'+r['id'],kind='reading_redemption',target_id=r['id'],
                    title=clipped(r['reward'],200),child=child,day=r['updated'][:10],detail=detail))
            # An initialized zero wallet alone must not turn an empty family into evidence.
            if reading_total or redemption_total:
                earned,active=c.execute("SELECT coalesce(sum(amount),0),coalesce(sum(CASE WHEN status<>'已撤销' THEN amount ELSE 0 END),0) FROM reading_awards WHERE child_id=?",(child_id,)).fetchone()
                totals={r['state']:r['cost'] for r in c.execute('SELECT state,sum(cost) AS cost FROM reading_redemptions WHERE child_id=? GROUP BY state',(child_id,))}
                reserved=totals.get('待兑现',0);spent=totals.get('已兑现',0);available=active-reserved-spent
                detail=(f'历史首次获得{earned}枚；待兑现预留{reserved}枚；已兑现使用{spent}枚；当前可用{available}枚。'
                    '历史累计包含后来撤销的奖项，重新确认不重复累计；可用余额已剔除撤销并扣除预留及已兑现。'
                    '累计成就不消耗余额；任务奖励与记录能量完全独立。待兑现不是实际已交付。')
                if available<0: detail='印章账目出现不一致，当前余额不能作可兑换依据，请家长核对。'
                groups['reading_balance'].append(dict(id='reading_balance:'+child_id,kind='reading_balance',target_id=child_id,
                    title='阅读印章与兑现余额',child=child,day=today.date().isoformat(),detail=detail))
        def relevance(item):
            if item['kind'] in ('calendar','timetable'):
                return (7 if calendar_intent else 0,0,keyword_rank(item['title']+' '+item['detail']),0,0)
            if item['kind'].startswith('reading'):
                priority=(6 if item['kind']=='reading_balance' and balance_intent or item['kind']=='reading_redemption' and redemption_intent
                          else 5 if item['kind']=='reading' else 3) if reading_intent else 0
                return (priority,0,keyword_rank(item['title']+' '+item['detail']),0,0)
            if item['kind']=='task': return task_ranks[item['target_id']]
            return (0,0,keyword_rank(item['title']+' '+item['detail']),0,0)
        for group in groups.values():
            group.sort(key=relevance,reverse=True)
            selected.extend(group[:4])
        selected.sort(key=relevance,reverse=True)
        selected=selected[:12]
        extra=[i for group in groups.values() for i in group if i not in selected]
        extra.sort(key=relevance,reverse=True)
        selected.extend(extra[:max(0,12-len(selected))])
        selected.sort(key=relevance,reverse=True)
        # Expand same-child parent/followup links, with a hard context cap.
        seen={i['id'] for i in selected};cursor=0
        while cursor<len(selected) and len(selected)<20:
            item=selected[cursor];cursor+=1
            if item['kind']!='record': continue
            row=c.execute('SELECT related_record_id FROM records WHERE id=? AND child=?',(item['target_id'],child)).fetchone()
            related=[dict(r) for r in c.execute('SELECT id,child,day,category,subject,title,note,source,score,total,related_record_id,followup_kind,assistance,practice_relation,comparison_note FROM records WHERE child=? AND (id=? OR related_record_id=?) ORDER BY day DESC,id DESC LIMIT 21',
                        (child,row['related_record_id'],item['target_id']))]
            for r in related:
                key='record:'+str(r['id'])
                if key not in seen and len(selected)<20:
                    selected.append(record_item(r));seen.add(key)
        # Keep the exact excerpts sent to the model as the returned citation details.
        for item in selected:
            if len(item['detail'])>1100:
                item['detail']=item['detail'][:1100]+'…（字段已截断）';shortened.add('字段')
        while selected and len(json.dumps(selected,ensure_ascii=False))>14500:
            selected.pop();shortened.add('上下文')
        selected_ids={i['target_id'] for i in selected if i['kind']=='record'}
        incomplete=False
        for item in selected:
            if item['kind']!='record': continue
            parent=c.execute('SELECT related_record_id FROM records WHERE id=? AND child=?',(item['target_id'],child)).fetchone()[0]
            descendants=[r[0] for r in c.execute('SELECT id FROM records WHERE child=? AND related_record_id=?',(child,item['target_id']))]
            missing=bool(parent and parent not in selected_ids or any(i not in selected_ids for i in descendants))
            incomplete|=missing
            item['detail']+='；直接后续记录数：'+str(len(descendants))+'；本次链路'+('未全部纳入，不能断言从未复测' if missing else '已包含此记录的直接关联')
    amounts={kind:sum(i['kind']==kind for i in selected) for kind in ['record','task','care','reading','reading_balance','reading_redemption']}
    included_unfinished=sum(i['kind']=='task' and i['target_id'] in unfinished for i in selected)
    days=[i['day'] for i in selected if i['kind']=='record']
    coverage=(f'当前北京时间：{today.strftime("%Y-%m-%d %H:%M")}。仅检索所选孩子的当前资料。'
              f'记录候选为按日期倒序最近{len(rows)}/{total_records}条；待办先按问题意图、当前状态、明确截止日期和反馈时间排序，再选{len(task_rows)}/{total_tasks}项候选，候选截断{total_tasks-len(task_rows)}项；'
              f'当前未完成（含待核查）共{len(unfinished)}项，本次纳入{included_unfinished}项、未纳入{len(unfinished)-included_unfinished}项。截止仅解析明确ISO日期，其他时间描述保留原文；'
              f'可读取陪伴建议{len(care_rows)}条，其中暂不考虑{sum(i["review_status"]=="declined" for i in care_rows)}条、延期{sum(i["review_status"]=="deferred" for i in care_rows)}条，包含历史，不能都视为当前待执行建议。按问题关键词及近况选取，并补充同一孩子的订正关联；'
              f'本次提供记录{amounts["record"]}条、待办{amounts["task"]}项、建议{amounts["care"]}条，最多20条。')
    if days: coverage+=f'本次记录日期为{min(days)}至{max(days)}。'
    if total_records>len(rows) or total_tasks>len(task_rows): coverage+='候选范围已截断，部分资料未全部检索。'
    if shortened: coverage+='部分字段或上下文已截断。'
    if incomplete: coverage+='部分订正链未全部纳入。'
    if care['error']: coverage+='陪伴资料核对提示：'+care['error']
    included_calendar=sum(i['kind'] in ('calendar','timetable') for i in selected)
    coverage+=(f"日历查询范围：{date_range['start']}至{date_range['end']}（北京时间日期）；已读同孩安排{len(calendar_events)}项、课表日期{len(calendar_tables)}项，本次纳入{included_calendar}项，未纳入{len(calendar_events)+len(calendar_tables)-included_calendar}项。"
               '没有录入不等于没有实际安排，也不能推定空闲；只有课次的课表不能推定上课钟点。')
    if calendar['source_error']: coverage+='日历缺口：'+calendar['source_error']+'。'
    if not (DATA/'日历来源.json').exists() and not calendar_tables: coverage+='学校日历与课表来源尚未录入。'
    elif not calendar_tables: coverage+='本范围没有载入该孩子的课表，可能未覆盖这些日期。'
    if reading_ready and (reading_total or redemption_total):
        coverage+=(f'阅读任务按最近更新时间选{len(reading_rows)}/{reading_total}项候选，本次纳入{amounts["reading"]}项；'
                   f'兑现记录按最近更新时间选{len(redemption_rows)}/{redemption_total}项候选，本次纳入{amounts["reading_redemption"]}项；'
                   f'印章余额摘要纳入{amounts["reading_balance"]}项，余额汇总该孩子全部奖项和兑现记录。阅读相关问题优先选择阅读证据。')
        if reading_total>len(reading_rows) or redemption_total>len(redemption_rows): coverage+='阅读或兑现候选范围已截断，较早项未全部检索。'
    else: coverage+='本次没有可读取的专用阅读任务或兑现记录，不以零余额推断实际奖励情况。'
    coverage+='帮助情况与练习关系按实际字段记录，空值为未知；旧的独立复测标签本身不能证明独立完成，不由分数变化推断掌握或前后可比较。不含附件正文、群聊原文、未录入资料及完整修改历史；本次未检索到不等于历史不存在。不能由成长能量推断奖励已兑现；待兑现与已兑现分别判断。'
    return selected,coverage

def teacher_query_evidence(child, question, start=None, end=None, now=None):
    # Query existing records without initializing optional tables or running a source check.
    with connect() as c:
        child_id = next(p['id'] for p in profiles(c) if p['name'] == child)
        teachers, rows = family_teachers.active_observations(c, child_id)
        if not teachers: return [], ''
        if not any(word in question for word in ['老师','教师','表扬'] + [t['display_name'] for t in teachers.values()]):
            return [], ''
        if start is None:
            inferred = calendar_text_range(question, (now or dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))).date())
            if inferred:
                first, last = inferred
                if not 0 <= (last-first).days < 31: raise ValueError('请选择按先后排列的1至31天（含首尾）')
                start, end = first.isoformat(), last.isoformat()
        if start: rows = [row for row in rows if start <= row['day'] <= end]
    rows.sort(key=lambda r: (teachers[r['teacher_id']]['display_name'] in question,
                             bool(teachers[r['teacher_id']]['subject'] and teachers[r['teacher_id']]['subject'] in question),
                             r['day'], r['updated']), reverse=True)
    evidence = []
    def excerpt(label, value, limit):
        return label + value[:limit] + ('…（节选）' if len(value) > limit else '')
    for row in rows[:6]:
        teacher = teachers[row['teacher_id']]
        # Reserve scope and provenance before shortening free text; never cut away whose praise this is.
        detail = '；'.join(['对象：' + {'household':'本家孩子','other_students':'其他学生的行为','class':'全班'}[row['target']],
            excerpt('来源：', row['source_url'] or row['source_id'] or '家长手动记录', 180),
            excerpt('行为或要求：', row['behavior'], 330),
            excerpt('老师明确说的理由：', row['teacher_reason'], 220) if row['teacher_reason'] else '尚未记录老师明确说的理由，原因未知',
            excerpt('家长待核实理解：', row['parent_note'], 220) if row['parent_note'] else '没有家长推测'])
        evidence.append(dict(id='teacher_observation:'+row['id'],kind='teacher',target_id=teacher['id'],
            title=teacher['display_name']+' · '+{'requirement':'明确要求','praise':'表扬记录','preference':'明确教学偏好'}[row['kind']]
                +' · '+{'household':'本家孩子','other_students':'其他学生','class':'全班'}[row['target']],
            child=child,day=row['day'],detail=detail))
    return evidence, ('老师观察范围：'+(start+'至'+end if start else '已保存历史，未限定日期')+'。本次另选同一孩子老师档案中最近或与问题相关的'+str(len(evidence))+'/'+str(len(rows))+
        '条有效观察。老师明确理由与家长理解分开；理由未记录就说未知。不能从一次表扬推断长期偏好、人格或偏爱某人；'
        '建议聚焦孩子可选择的具体学习行为，不建议送礼、讨好或牺牲休息。公开网页是未核对来源资料，不是事实自动认证，本次未作为偏好证据。')


def ask_family(obj):
    if not isinstance(obj,dict) or set(obj)-{'child','question','start','end'}: raise ValueError('查询字段不正确')
    if ('start' in obj)!=('end' in obj) or 'start' in obj and (not isinstance(obj['start'],str) or not isinstance(obj['end'],str)):
        raise ValueError('查询日期须同时提供有效的开始和结束日期，或都不填写')
    child=clean(obj,'child',100);question=clean(obj,'question',1000)
    names=child_names()
    if child not in names: raise ValueError('请选择当前档案中的孩子')
    child=names[child]
    if not question: raise ValueError('请填写1000字以内的问题')
    now=dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    date_range=calendar_query_range(question,obj.get('start'),obj.get('end'),now=now)
    evidence,coverage=query_evidence(child,question,date_range['start'],date_range['end'],now=now)
    teacher_evidence,teacher_coverage=teacher_query_evidence(child,question,
        None if date_range['defaulted'] else date_range['start'], None if date_range['defaulted'] else date_range['end'], now=now)
    if teacher_coverage:
        evidence=(teacher_evidence+evidence)[:12]
        coverage='以下常规资料数量是合并老师证据前的候选统计，不等于最终纳入数量：'+coverage+teacher_coverage
        coverage+='最终提供'+str(len(teacher_evidence))+'条老师观察和'+str(len(evidence)-len(teacher_evidence))+'条常规资料，省略部分不能据此视为不存在。'
    if not evidence:
        return dict(answer='当前可检索的记录、待办和陪伴建议中没有这个孩子的可用资料，暂时无法回答。请先补充相关记录；这不表示实际没有发生。日历和课表没录入不代表没有安排或空闲。',citations=[],coverage=coverage,calendar_range=date_range)
    result=family_llm.answer_question(evidence[0]['child'],question,evidence,coverage,data_path=DATA)
    # The model selects IDs only. Never use model-provided titles, children or targets.
    mapping={item['id']:item for item in evidence}
    return dict(answer=result['answer'],citations=[mapping[i] for i in result['citation_ids']],coverage=coverage,calendar_range=date_range)

def calendar_proposal_date(phrase,text,today):
    """Resolve a quoted date using the existing query rules; never trust model dates alone."""
    if not phrase:return ''
    matches=list(re.finditer(re.escape(phrase),text))
    # Do not accept a chopped qualifier: 周一 inside 下周一, or 9月1日 inside 2027年9月1日.
    if not matches or not any(not re.search(r'(?:每个?|(?:下下?|上上?|本|这)个?|[0-9年月一二三四五六七八九十])$',text[:m.start()]) and not re.match(r'[0-9年月日号一二三四五六七八九十]|(?:之|以)?[前后]|左右',text[m.end():]) for m in matches):
        raise family_llm.LLMDraftError('日期引用不完整或不在原话中，请重新整理')
    if re.search(r'每(?:个)?(?:周|星期|月)|每[天日]',phrase):raise ValueError('重复规则没有指定起点日期')
    value=re.sub(r'(上上|下下|上|下|本|这)个(?=周|星期)',r'\1',phrase)
    def number(token):
        if token.isdigit():return int(token)
        digits='零一二三四五六七八九'
        if '十' in token:
            a,b=token.split('十');return (digits.index(a) if a else 1)*10+(digits.index(b) if b else 0)
        return digits.index(token)
    value=re.sub(r'([一二三四五六七八九十]{1,3})(?=[月日号])',lambda m:str(number(m[1])),value)
    value=re.sub(r'(今年|明年|后年)(?=\d+月)',lambda m:str(today.year+{'今年':0,'明年':1,'后年':2}[m[1]])+'年',value)
    value=re.sub(r'(\d{4})-(\d{1,2})-(\d{1,2})',lambda m:f'{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}',value)
    # Month boundaries have exact meanings; vague "下月" alone still stays unknown.
    boundary=re.fullmatch(r'(?:从|到|至|截至)?(本|这(?:个)?|下(?:个)?)?月(初|底|末)(?:开始|起|为止|止)?',value)
    if boundary:
        year,month=today.year,today.month+(1 if (boundary[1] or '').startswith('下') else 0)
        if month==13:year+=1;month=1
        first=dt.date(year,month,1)
        if boundary[2]=='初':return first.isoformat()
        next_month=dt.date(year+1,1,1) if month==12 else dt.date(year,month+1,1)
        return (next_month-dt.timedelta(days=1)).isoformat()
    # Query extraction tolerates surrounding prose; a proposed date must not drop unknown qualifiers.
    exact=re.fullmatch(r'(?:从|自|到|至|截至)?(.+?)(?:开始|起|为止|止)?',value)
    if not exact or not re.fullmatch(r'(?:\d{4}-\d{2}-\d{2}|(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]?|大后天|后天|明天|今天|昨天|前天|(?:上上|下下|上|下|本|这)?(?:周|星期)[一二三四五六日天末]?)(?:上午|下午|晚上|早上|早晨|晚间)?',exact[1]):
        raise ValueError('日期限定还需人工核对')
    bounds=calendar_text_range(value,today)
    if bounds and bounds[0]==bounds[1]:
        if bounds[0]<today and re.match(r'(?:周|星期)[一二三四五六日天]',exact[1]):raise ValueError('未限定的星期已过去，请确认日期')
        return bounds[0].isoformat()
    if bounds and re.search(r'(?:从|自).*(?:周|星期)(?:开始|起)$',value):return bounds[0].isoformat()
    raise ValueError('日期还不是明确的一天')


def calendar_draft_from_text(obj):
    if not isinstance(obj,dict) or set(obj)!={'text','child_ids'}: raise ValueError('请提供安排文字和明确选择的孩子')
    text=clean(obj,'text',2000)
    if not text: raise ValueError('请写一句想安排的事')
    children=profiles();known={p['id']:p['name'] for p in children};selected=obj['child_ids']
    if not isinstance(selected,list) or any(not isinstance(i,str) or i not in known for i in selected) or len(set(selected))!=len(selected):
        raise ValueError('请选择现有孩子，或留空后在草稿里确认')
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date();reference=today.isoformat();notes=[]
    intent='cancel' if re.match(r'^(?:请|帮我)?取消',text) else 'edit' if re.match(r'^(?:请|帮我)?(?:把[^，,。；;\n不别]{0,80}?)?(?:改期|改到|改成|改为|推迟|提前到|挪到|调整原|修改原)',text) else ''
    if intent:
        return dict(intent=intent,draft=None,needs_review=['这句话涉及已有安排，请从日历打开原安排，再修改或取消；没有新增任何安排。'],reference_date=reference)
    named=[ident for ident,name in known.items() if name and name in text]
    if re.search(r'所有孩子|全家',text) or len(known)==2 and re.search(r'两个孩子|两位孩子',text): named=list(known)
    if selected and any(ident not in selected for ident in named):
        allowed=[];notes.append('文字提到的孩子与所选孩子不一致，请重新确认归属。')
    else: allowed=selected or named
    if len(known)!=2 and re.search(r'两个孩子|两位孩子',text) and len(selected)!=2:
        allowed=[];notes.append('请明确这次参加的是哪两个孩子。')
    try: inferred=calendar_text_range(text,today)
    except (ValueError,OverflowError):
        inferred=None
    day_hint=inferred[0].isoformat() if inferred and inferred[0]==inferred[1] else ''
    if re.search(r'每(?:个)?(?:周|星期)',text) and not re.search(r'\d{4}-\d{2}-\d{2}|\d+月\d+|今天|明天|后天',text):
        day_hint=''
    result=family_llm.calendar_draft(text,[dict(id=i,name=n) for i,n in known.items()],allowed,reference,day_hint,data_path=DATA)
    intent=result.pop('intent');notes.extend(result.pop('needs_review'))
    if intent!='create':
        notes.append('请从日历打开原安排修改或取消。' if intent in ('edit','cancel') else '这句话尚未明确要新增什么，请补充安排内容；查询可用“查资料”。')
        return dict(intent=intent,draft=None,needs_review=list(dict.fromkeys(notes)),reference_date=reference)
    try:
        for key in ('day','until'):
            family_calendar._day(result[key],optional=True)
            phrase=result.pop(key+'_text')
            try: resolved=calendar_proposal_date(phrase,text,today)
            except ValueError:
                result[key]='';notes.append(('起点' if key=='day' else '截止')+'日期尚需核对：'+phrase);continue
            if result[key] and resolved!=result[key]:raise ValueError('日期与原话无法核对')
            result[key]=resolved
        mode=result['repeat'];patterns={'daily':r'每[天日]','weekends':r'每(?:个)?周末','weekly':r'每(?:个)?(?:周|星期)','monthly':r'每(?:个)?月'}
        if mode!='none' and not re.search(patterns[mode],text):raise ValueError('重复方式没有原话依据')
        if result['until'] and mode=='none':raise ValueError('单次安排不能保存循环截止日')
        days=result['repeat_days'];limit=7 if mode=='weekly' else 31 if mode=='monthly' else 0
        if len(days)>limit or len(set(days))!=len(days) or any(not 1<=d<=limit for d in days):raise ValueError('重复日期不能重复或越界')
        periods=[dict(start_time=result['start_time'],end_time=result['end_time'])]+result['extra_times']
        if mode=='none' and result['extra_times']:raise ValueError('单次安排不能包含循环时段')
        for period in periods:
            for key in ('start_time','end_time'):family_calendar._clock(period[key])
            if period['end_time'] and (not period['start_time'] or period['end_time']<=period['start_time']):raise ValueError('结束时间须晚于开始')
        result['extra_times']=[dict(p,id=secrets.token_hex(8)) for p in result['extra_times']]
        # Validate known fields with the saving path. Temporary placeholders only permit an incomplete draft;
        # they never enter the returned proposal, a prompt, or any stored record.
        known_periods=[p for p in periods if p['start_time']]
        check=dict(result,day=result['day'] or reference,until=result['until'] if result['day'] else '',
                   title=result['title'] or '待核对',child_ids=result['child_ids'] or list(known)[:1] or ['draft'],
                   **(known_periods[0] if known_periods else dict(start_time='',end_time='')),
                   extra_times=[dict(p,id=f'{n:016x}') for n,p in enumerate(known_periods[1:])])
        family_calendar.Store._fields(check,set(known) or {'draft'})
    except (ValueError,TypeError):
        raise family_llm.LLMDraftError('日历草稿日期、钟点或重复规则无法核验，请重试或手动填写') from None
    result['status']='tentative'
    if mode=='none' and re.search(r'每(?:天|日|月|个?周末|周|星期)',text):notes.append('原话涉及循环，当前尚未整理出明确规则，请在表单核对。')
    if mode in ('weekly','monthly') and not days:notes.append('请核对每周哪几天。' if mode=='weekly' else '请核对每月哪几日；留空时表单沿用起点的月日。')
    if len(periods)>1 and any(not p['start_time'] for p in periods):notes.append('每天多个时段已分开，请补充尚未明确的开始钟点。')
    if not result['title']: notes.append('请补充具体要安排什么。')
    if not result['child_ids']: notes.append('请明确选择参加的孩子。')
    if not result['day']: notes.append('请确认具体日期，系统没有替你选择今天或周末某一天。')
    notes.append('这是未保存的暂定草稿，请核对后再保存。')
    return dict(intent='create',draft=result,needs_review=list(dict.fromkeys(notes)),reference_date=reference)

def transcribe_material(obj):
    ident=clean(obj,'attachment',32)
    if not re.fullmatch('[a-f0-9]{32}',ident): raise ValueError('请选择一份已上传的语音')
    with connect() as c: row=c.execute('SELECT * FROM uploads WHERE id=?',(ident,)).fetchone()
    if row is None or row['mime'] not in ['audio/wav','audio/mpeg','audio/mp4','audio/webm','audio/ogg']:
        raise ValueError('请选择一份已上传的语音')
    path=DATA/'uploads'/ident
    if path.is_symlink(): raise ValueError('原件无法读取')
    with path.open('rb') as f: raw=f.read(MAX_UPLOAD+1)
    if not raw or len(raw)>MAX_UPLOAD: raise ValueError('语音原件为空或超过20MB')
    mime=row['mime']
    if mime in ('audio/mp4','audio/webm','audio/ogg'):
        # Old uploads used extension-only MIME labels; recheck before sending any bytes to ASR.
        actual=container_mime(path,{'audio/mp4':'.mp4','audio/webm':'.webm','audio/ogg':'.ogg'}[mime])
        if not actual.startswith('audio/'): raise ValueError('此原件含视频，仅支持保存回放，尚未支持视频转写')
    if mime=='audio/webm':
        # WhisperKit cannot decode browser WebM; pipe-only decoding cannot fetch URLs.
        try:
            result=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','pipe',
                '-i','pipe:0','-t','181','-ac','1','-ar','16000','-f','s16le','pipe:1'],
                input=raw,capture_output=True,check=True,timeout=45)
        except (OSError,subprocess.SubprocessError):
            raise family_llm.LLMDraftError('录音格式转换失败，请重试或上传WAV、M4A、OGG；原件仍保留') from None
        if not result.stdout or len(result.stdout)>180*16000*2:
            raise ValueError('请提供3分钟以内且包含声音的录音')
        out=io.BytesIO()
        with wave.open(out,'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(result.stdout)
        raw=out.getvalue();mime='audio/wav'
    return family_llm.transcribe_audio(raw,mime)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def json_body(self,body,kind):
        if len(body)>=1024 and kind.startswith('application/json'):
            headers={'Vary':'Accept-Encoding'}
            if accepts_gzip(self.headers.get('Accept-Encoding','')):
                return gzip.compress(body,mtime=0),{**headers,'Content-Encoding':'gzip'}
            return body,headers
        return body,{}
    def reply(self,code,body,kind='application/json; charset=utf-8',disposition=None,preview=False,headers=None):
        if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode()
        body,encoding=self.json_body(body,kind)
        self.send_response(code);self.send_header('Content-Type',kind)
        if code != 304: self.send_header('Content-Length',str(len(body)))
        for key,value in {'Cache-Control':'no-store',**encoding,**(headers or {})}.items(): self.send_header(key,value)
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','SAMEORIGIN' if preview else 'DENY')
        if disposition: self.send_header('Content-Disposition',disposition)
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors "+("'self'" if preview else "'none'"))
        self.end_headers();self.wfile.write(body)
    def reply_static(self,files,kind,reply=None):
        body,compressed,etag=asset(files)
        headers={'Cache-Control':'private, no-cache','ETag':etag,'Vary':'Accept-Encoding'}
        if len(body)>=1024 and accepts_gzip(self.headers.get('Accept-Encoding','')):
            body=compressed;headers['Content-Encoding']='gzip'
        matches=self.headers.get('If-None-Match','').split(',')
        unchanged=any(tag.strip()=='*' or tag.strip().removeprefix('W/')==etag.removeprefix('W/') for tag in matches)
        return (reply or self.reply)(304 if unchanged else 200,b'' if unchanged else body,kind,headers=headers)
    def local_host(self):
        host=self.headers.get('Host','').split(':')[0]
        # Tailscale Serve forwards its validated hostname to this loopback-only service.
        allowed={'127.0.0.1','localhost',os.environ.get('FAMILY_HOST','')}
        if host == os.environ.get('FAMILY_HOST'):
            return bool(os.environ.get('FAMILY_USER')) and self.headers.get('Tailscale-User-Login') == os.environ['FAMILY_USER']
        return bool(host) and host in allowed
    def authorize_request(self):
        def deny(status, message, headers=None):
            self.close_connection=True
            self.reply(status,{'error':message},headers=headers)
            return False
        try:
            hosts=self.headers.get_all('Host',[])
            if len(hosts)!=1 or len(hosts[0])>255 or any(ord(c)<33 or ord(c)==127 for c in hosts[0]): raise ValueError()
            parsed=urlsplit('//'+hosts[0])
            if not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment or parsed.port==0: raise ValueError()
            host=parsed.hostname.lower()
        except ValueError:
            return deny(403,'访问地址未授权')
        path=urlparse(self.path).path
        child_request = 'X-Child-CSRF' in self.headers or any(piece.strip().startswith(family_child.COOKIE+'=')
            for piece in self.headers.get('Cookie','').split(';'))
        # Loopback tools stay local. A forwarded request cannot claim this exception by changing Host.
        forwarded=any(name in self.headers for name in ('Forwarded','X-Forwarded-For','X-Forwarded-Host',
                       'X-Forwarded-Proto','X-Real-IP','Tailscale-User-Login'))
        if host in ('127.0.0.1','localhost') and not forwarded and self.client_address[0] in ('127.0.0.1','::1'):
            if child_request and path!='/child' and not path.startswith('/child/'):
                return deny(403,'孩子凭据不能用于家长入口，请从孩子页面操作')
            return True
        try:
            config=family_access.read_config(DATA)
            lan=family_access.lan_config(config)
            if lan and parsed.netloc.lower()==urlsplit(lan['base_url']).netloc.lower(): config=lan
        except family_access.AccessError as error:
            return deny(503,str(error))
        if config is None:
            if host in ('127.0.0.1','localhost'): return deny(403,'转发访问需要配置家庭认证')
            return True if self.local_host() else deny(403,'访问地址未授权')
        if family_access.lan_entry(config['base_url']):
            if forwarded or not (family_access.lan_address(self.client_address[0]) or self.client_address[0] in ('127.0.0.1','::1')):
                return deny(403,'此入口仅供家庭局域网直接访问')
        allowed={'127.0.0.1','localhost',urlsplit(config['base_url']).hostname,os.environ.get('FAMILY_HOST','')}
        if host not in allowed: return deny(403,'访问地址未授权')
        path=urlparse(self.path).path
        if path==CA_ROUTE and family_access.tls_entry(config['base_url']): return True  # Public CA certificate for phone trust.
        if path=='/child' or path.startswith('/child/'):
            return True  # The child router requires its own invite/session; no parent identity is inherited.
        # Explicit home-network trust: exact configured origin, direct private peer,
        # and no proxy headers were checked above. Public/child entry stays separate.
        if (os.environ.get('FAMILY_LAN_NO_LOGIN') == '1'
                and family_access.lan_entry(config['base_url'])
                and parsed.netloc.lower() == urlsplit(config['base_url']).netloc.lower()):
            if child_request:
                return deny(403,'孩子凭据不能用于家长入口，请从孩子页面操作')
            if path == '/login':
                self.reply(303,b'',headers={'Location':'/'})
                return False
            if path not in ('/api/parent/login','/api/parent/logout','/login.js'):
                return True
        try:
            if family_access.dispatch(self,config,connect,ROOT): return False
            if family_access.session_authorized(self.headers,config,connect): return True
        except (OSError,sqlite3.Error):
            return deny(503,'登录状态暂不可读取，请稍后重试')
        has_cookie=family_access.has_session_cookie(self.headers)
        if (not has_cookie or path=='/calendar.ics') and family_access.authorized(self.headers,config): return True
        if self.command=='GET' and path=='/' and 'text/html' in self.headers.get('Accept',''):
            self.reply(303,b'',headers={'Location':urlsplit(config['base_url']).path.rstrip('/')+'/login'})
            return False
        return deny(401,'请登录家庭账号后重试，当前输入请保留',{'WWW-Authenticate':'Basic realm="Family Agent", charset="UTF-8"'} if path=='/calendar.ics' else {})
    def bridge_authorized(self):
        secret=os.environ.get('FAMILY_PRINT_BRIDGE_TOKEN','')
        header=self.headers.get('Authorization','')
        return bool(secret) and secrets.compare_digest(header.encode(),('Bearer '+secret).encode())
    def do_GET(self):
        if not self.authorize_request(): return
        if urlparse(self.path).path==CA_ROUTE:
            certificate=family_tls.ca_certificate(DATA)
            if certificate is None: return self.reply(404,{'error':'尚未签发家庭证书'})
            return self.reply(200,certificate,'application/x-x509-ca-cert',disposition='attachment; filename="family-ca.crt"')
        path=urlparse(self.path).path
        if family_child.dispatch_get(SimpleNamespace(**globals()),self,path): return
        try:
            if path.startswith('/api/print/bridge/'):
                if not self.bridge_authorized(): return self.reply(403,{'error':'打印桥接未授权'})
                if path.startswith('/api/print/bridge/pdf/'):
                    claim=self.headers.get('X-Print-Claim','')
                    if not re.fullmatch(r'[A-Za-z0-9_-]{43}',claim): return self.reply(403,{'error':'打印领取凭据无效'})
                    body,name=print_store().claimed_pdf(path[len('/api/print/bridge/pdf/'):],claim)
                    return self.reply(200,body,'application/pdf',"attachment; filename*=UTF-8''"+quote(name,safe=''))
                return self.reply(404,{'error':'不存在'})
            if path=='/api/child-access': return self.reply(200,family_child.parent_action(SimpleNamespace(**globals()),'state',{}))
            if path=='/api/motivation':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'child_id'} or any(len(v)!=1 or len(v[0])>100 for v in query.values()):
                    return self.reply(400,{'error':'请只选择一个孩子','code':'motivation_query_invalid'})
                return self.reply(200,motivation_snapshot_for_child(query.get('child_id',[''])[0]))
            if path=='/api/calendar/timetables': return self.reply(200,dict(timetables=family_calendar.Store(connect,profiles,DATA,initialize=False).saved_timetables()))
            if path=='/api/cache-stats': return self.reply(200,_projection_stats())
            if path=='/api/state': return self.reply(200,_cached_projection('state',None,None,snapshot,serialize=True))
            if path in family_photo_batch.GET_ROUTES:
                # Read only: opening or refreshing a batch never calls a model or advances its steps.
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if any(len(v)!=1 or len(v[0])>100 for v in query.values()): return self.reply(400,{'error':'查询格式不正确'})
                try: return self.reply(200,family_photo_batch.GET_ROUTES[path](SimpleNamespace(**globals()),query))
                except family_photo_batch.BatchError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
            if path=='/api/day':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'child_id','day'} or any(len(v)!=1 or len(v[0])>100 for v in query.values()):
                    return self.reply(400,{'error':'请只选择一个孩子和一天','code':'day_query_invalid'})
                child=query.get('child_id',[''])[0];day=query.get('day',[''])[0]
                try: return self.reply(200,_cached_projection('day',child,day,lambda: day_view(child,day),serialize=True))
                except TaskError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
            if path=='/api/wrong/topic':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'name','days'} or any(len(v)!=1 for v in query.values()):
                    return self.reply(400,{'error':'只支持 name 和 days 两个参数','code':'topic_query_invalid'})
                try:
                    return self.reply(200,wrong_review_store().topic_items(query.get('name',[''])[0],query.get('days',['30'])[0]))
                except ValueError as e:
                    return self.reply(400,{'error':str(e),'code':'topic_query_invalid'})
                except family_wrong_review.WrongReviewError as e:
                    return self.reply(e.status,dict(error=str(e),code=e.code))
            if path=='/api/wrong/topics':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'days'} or any(len(v)!=1 for v in query.values()):
                    return self.reply(400,{'error':'只支持 days 一个参数','code':'topics_query_invalid'})
                try:
                    return self.reply(200,wrong_review_store().topics(query.get('days',['30'])[0]))
                except ValueError as e:
                    return self.reply(400,{'error':str(e),'code':'topics_query_invalid'})
                except family_wrong_review.WrongReviewError as e:
                    return self.reply(e.status,dict(error=str(e),code=e.code))
            if path=='/api/wrong/drill':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'topic','count','days'} or any(len(v)!=1 for v in query.values()):
                    return self.reply(400,{'error':'只支持 topic、count 和 days 三个参数','code':'drill_query_invalid'})
                try:
                    return self.reply(200,wrong_review_store().drill(query.get('topic',[''])[0],
                                                                    query.get('count',['5'])[0],
                                                                    query.get('days',['30'])[0]))
                except family_wrong_review.WrongReviewError as e:
                    return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e:
                    return self.reply(400,{'error':str(e),'code':'drill_query_invalid'})
            if path=='/api/wrong/advice':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)-{'days','limit'} or any(len(v)!=1 for v in query.values()):
                    return self.reply(400,{'error':'只支持 days 和 limit 两个参数','code':'advice_query_invalid'})
                try:
                    return self.reply(200,wrong_review_store().advice(query.get('days',['30'])[0],query.get('limit',['3'])[0]))
                except family_wrong_review.WrongReviewError as e:
                    return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e:
                    return self.reply(400,{'error':str(e),'code':'advice_query_invalid'})
            if path=='/api/agent/collector': return self.reply(200,agent_store().collector_plan())
            if path=='/api/agent/fragment/plan': return self.reply(200,agent_store().collector_plan(fragment=True))
            if path=='/api/teachers': return self.reply(200,teacher_store().snapshot())
            if path=='/api/settings': return self.reply(200,settings_store().snapshot())
            if path=='/api/agent': return self.reply(200,agent_store().snapshot())
            if path=='/api/goals': return self.reply(200,goals_snapshot())
            if path=='/api/goals/feedback-receipt':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'id','request_key','source'} or any(len(values)!=1 for values in query.values()):
                    raise family_agent.AgentError('请提供唯一的目标、来源和提交标识')
                store=family_goals.Store(SimpleNamespace(**globals()),agent_store(read_only=True))
                return self.reply(200,store.feedback_receipt(query['id'][0],query['request_key'][0],query['source'][0]))
            if path=='/api/agent/expired':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if any(len(values)!=1 for values in query.values()): raise family_agent.AgentError('页码不正确')
                return self.reply(200,agent_store(read_only=True).expired_page((query.get('child_id') or [''])[0],(query.get('offset') or ['0'])[0]))
            if path=='/api/agent/messages':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if any(len(values)!=1 for values in query.values()):
                    raise family_agent.AgentError('请选择唯一的孩子和消息日期')
                try: return self.reply(200,agent_store(read_only=True).school_messages({key:values[0] for key,values in query.items()},upload_info))
                except (OSError,sqlite3.Error):
                    raise family_agent.AgentError('已保存消息暂不可读取，原记录保留，请稍后重试',503,'messages_unavailable') from None
            if path=='/api/agent/message':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if any(len(values)!=1 for values in query.values()):
                    raise family_agent.AgentError('请提供唯一的孩子、来源和消息编号')
                try: return self.reply(200,agent_store(read_only=True).message({key:values[0] for key,values in query.items()},upload_info))
                except (OSError,sqlite3.Error):
                    raise family_agent.AgentError('已保存消息暂不可读取，原记录保留，请稍后重试',503,'message_unavailable') from None
            if path=='/api/study':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'child_id','day'} or any(len(v)!=1 for v in query.values()):
                    raise family_study.StudyError('请提供唯一的孩子和日期')
                return self.reply(200,study_store().snapshot(query['child_id'][0],query['day'][0]))
            if path=='/api/calendar':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'start','end'} or any(len(v)!=1 for v in query.values()):
                    raise family_calendar.CalendarError('请提供唯一的开始及结束日期')
                return self.reply(200,calendar_snapshot(query['start'][0],query['end'][0]))
            if path=='/calendar.ics':
                if urlparse(self.path).query: raise family_calendar.CalendarError('家庭日历订阅不接受筛选参数')
                return self.reply(200,calendar_subscription(),'text/calendar; charset=utf-8','inline; filename="family-calendar.ics"')
            if path=='/api/record/history' or path.startswith('/api/record/history/'):
                ident=path.removeprefix('/api/record/history/')
                if not re.fullmatch(r'[1-9][0-9]{0,18}',ident) or int(ident)>9223372036854775807:
                    return self.reply(400,dict(error='记录编号须为有效正整数'))
                try: result=record_history(int(ident))
                except (ValueError,TypeError,OverflowError): return self.reply(500,dict(error='当前记录格式无法读取，资料未更改'))
                return self.reply(200,result) if result is not None else self.reply(404,dict(error='当前记录不存在，无法读取其更正历史'))
            if path=='/api/record/video':
                # Parent-only read of the task-video drafts: no model, no probe, no write. A retry reuses /api/agent/action with the returned job_id.
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True);ident=query.get('record_id',[''])[0]
                if set(query)!={'record_id'} or len(query['record_id'])!=1 or not re.fullmatch(r'[1-9][0-9]{0,18}',ident) or int(ident)>9223372036854775807:
                    return self.reply(400,dict(error='请提供唯一的记录编号，且须为有效正整数'))
                try: return self.reply(200,family_task_video.view(SimpleNamespace(**globals()),agent_store(read_only=True),int(ident)))
                except sqlite3.OperationalError:  # An absent or old database without the tables: an explicit refusal, no table created, none of the error's text shown.
                    return self.reply(503,dict(error='家庭资料库尚未建立或暂时无法读取，视频草稿暂不可用；本次读取未更改任何资料',code='storage_unavailable'))
            if path=='/api/print/homework/materials':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'task_id'} or len(query['task_id'])!=1:
                    raise family_print.PrintError('请提供唯一的原作业编号')
                try:
                    with connect_read_only() as c:
                        c.execute('BEGIN')
                        context=homework_material_context(c,query['task_id'][0],listing=True)
                        category=context['task'].get('agenda',{}).get('category')
                        basis=homework_print_basis(c,context['task']) if category=='homework' else None
                        states=homework_material_states(c,context)
                except sqlite3.OperationalError:
                    return self.reply(503,dict(error='作业资料暂时无法读取；本次读取未更改任何资料',code='storage_unavailable'))
                files=[dict(source=dict(type='upload',id=ident),name=value['name'],origin=value['origin'],**({'owner_task_id':value['owner_task_id']} if value.get('owner_task_id') else {}),
                            role_label=MATERIAL_ROLES.get(value['origin'],'原件（用途未注明）'),**states.get(ident,MATERIAL_SAVED))
                       for ident,value in context['allowed'].items() if value['origin']!='review_result']
                return self.reply(200,dict(task={key:context['task'][key] for key in ('id','child')},category=category,files=files,school_error=context['school_error'],print_basis=basis,task_title=context['task']['title']))
            if path=='/api/print/homework/sources':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if (set(query)!={'task_id','record_id'} or any(len(v)!=1 for v in query.values())
                        or not re.fullmatch(r'[1-9][0-9]{0,18}',query['record_id'][0])):
                    raise family_print.PrintError('请提供唯一的作业和已保存作答编号')
                with connect() as c: context=homework_review_context(c,query['task_id'][0],int(query['record_id'][0]))
                sources=[dict(type='upload',id=ident,name=value['name'],mime=value['mime'],size=value['size'],origin=value['origin'])
                         for ident,value in context['allowed'].items()]
                return self.reply(200,dict(sources=sources,created=context['record']['created'],school_error=context['school_error']))
            if path=='/api/print/homework/saved-review':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if (set(query)!={'task_id','record_id'} or any(len(v)!=1 for v in query.values())
                        or not re.fullmatch(r'[1-9][0-9]{0,18}',query['record_id'][0])):
                    raise family_print.PrintError('请提供唯一的作业和已保存检查编号')
                return self.reply(200,homework_saved_review(query['task_id'][0],int(query['record_id'][0])))
            if path=='/api/reading/cover':
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'task_id','child_id','version'} or any(len(v)!=1 for v in query.values()) or not re.fullmatch(r'[1-9][0-9]{0,9}',query['version'][0]):
                    raise family_reading.ReadingError('封面需要当前孩子、阅读约定与版本')
                body,mime=reading_store().cover(dict(id=query['task_id'][0],child_id=query['child_id'][0],version=int(query['version'][0])))
                return self.reply(200,body,mime)
            if path.startswith('/api/original/preview/'):
                ident=path.removeprefix('/api/original/preview/');query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                if set(query)!={'child_id'} or any(len(v)!=1 for v in query.values()): raise family_print.PrintError('首页预览须保留当前孩子','preview_not_allowed',403)
                refresh=self.headers.get_all('X-Family-Preview-Refresh',[])
                if refresh not in ([],['1']): raise family_print.PrintError('首页重试请求不正确','preview_not_allowed',403)
                with connect() as c:
                    profile=next((p for p in profiles(c) if p['id']==query['child_id'][0]),None)
                    if profile is None: raise family_print.PrintError('当前孩子不存在','preview_not_allowed',403)
                    family_reading.validate_record_attachments(c,profile['id'],[ident])
                    names=child_names(c)
                    for record in c.execute('SELECT child,attachments FROM records WHERE attachments LIKE ?',('%'+ident+'%',)):
                        if ident in json.loads(record['attachments']) and names.get(record['child'],record['child'])!=profile['name']:
                            raise family_print.PrintError('原件不属于当前孩子','preview_not_allowed',403)
                    image,key=family_preview.first_page(DATA,c,ident,refresh=bool(refresh))
                return self.reply(200,image,'image/png',headers={'ETag':'"'+key+'"'})
            if path=='/api/print/jobs': return self.reply(200,dict(jobs=print_store().list_jobs()))
            if path.startswith('/api/print/preview/'):
                body,name=print_store().preview(path[len('/api/print/preview/'):])
                return self.reply(200,body,'application/pdf',"inline; filename*=UTF-8''"+quote(name,safe=''),preview=True)
            if path=='/api/topic/engine.js':
                try: return self.reply(200,family_taxonomy.engine_bytes(),'text/javascript; charset=utf-8')
                except family_taxonomy.TaxonomyError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
            if path=='/app.bundle.js':
                return self.reply_static(tuple(ROOT/name for name in BUNDLE),'text/javascript; charset=utf-8')
            if path in STATIC:
                p=ROOT/STATIC[path]
                if not p.is_file(): return self.reply(404,{'error':'不存在'})
                kind='text/html' if path=='/' else 'text/css' if path.endswith('.css') else 'text/javascript'
                return self.reply_static((p,),kind+'; charset=utf-8')
            if path.startswith('/upload/'):
                ident=path[len('/upload/'):]
                if not re.fullmatch(r'[a-f0-9]{32}',ident): return self.reply(404,{'error':'附件不存在'})
                with connect() as c: row=c.execute('SELECT * FROM uploads WHERE id=?',(ident,)).fetchone()
                p=DATA/'uploads'/ident
                if row is None or p.is_symlink() or not p.is_file(): return self.reply(404,{'error':'附件不存在'})
                media=row['mime'].startswith(('audio/','video/'))
                mode='inline' if media or row['mime'].startswith('image/') else 'attachment'
                # ponytail: uploads are capped at 20MB; stream ranges if that cap grows.
                body=p.read_bytes();status=200;headers={'Accept-Ranges':'bytes'} if media else {}
                if media and self.headers.get('Range'):
                    total=len(body);match=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers['Range'])
                    start,end=0,total-1
                    if match and any(match.groups()):
                        left,right=match.groups()
                        try:
                            start=int(left) if left else max(0,total-int(right))
                            end=min(int(right),total-1) if left and right else total-1
                        except ValueError: match=None
                    else: match=None
                    if not match or start>end or start>=total:
                        return self.reply(416,b'',row['mime'],headers={'Content-Range':f'bytes */{total}','Accept-Ranges':'bytes'})
                    body=body[start:end+1];status=206;headers['Content-Range']=f'bytes {start}-{end}/{total}'
                return self.reply(status,body,row['mime'],mode+"; filename*=UTF-8''"+quote(row['name'],safe=''),headers=headers)
            if path.startswith('/attachment/'):
                name=unquote(path[len('/attachment/'):]);base=(DATA/'attachments').resolve();p=(base/name).resolve()
                if p.parent!=base or not p.is_file(): return self.reply(404,{'error':'附件不存在'})
                return self.reply(200,p.read_bytes(),'application/octet-stream')
            return self.reply(404,{'error':'不存在'})
        except (family_print.PrintError,family_reading.ReadingError,family_calendar.CalendarError,ProfileError,family_child.ChildError,family_agent.AgentError,family_study.StudyError,family_settings.SettingsError,family_teachers.TeacherError,family_motivation.MotivationError) as e: return self.reply(e.status,dict(error=str(e),code=e.code))
        except (OSError,sqlite3.Error,json.JSONDecodeError): return self.reply(500,{'error':'读取失败，记录未更改'})
    def do_POST(self):
        # An accepted POST may write. Clear when it is accepted and again when it ends, so a concurrent poll can neither
        # serve the pre-write projection nor leave a pre-write result behind when this one finishes. A POST refused by
        # authorization, bridge authorization, CSRF or the child router's own checks never reaches a write, so it leaves the
        # cache and its warmer alone.
        self._post_accepted=False
        try:
            return self._do_POST()
        finally:
            if self._post_accepted: _clear_projection_cache()

    def accept_post(self):
        if not self._post_accepted:
            self._post_accepted=True
            _clear_projection_cache()

    def _do_POST(self):
        if not self.authorize_request(): return
        path=urlparse(self.path).path
        # The child router calls self.accept_post() itself, only after its own route, request, invitation or session and CSRF
        # checks pass and right before its first write; a child POST it refuses never clears the cache.
        if family_child.dispatch_post(SimpleNamespace(**globals()),self,path): return
        bridge=path.startswith('/api/print/bridge/')
        if bridge:
            if not self.bridge_authorized(): return self.reply(403,{'error':'打印桥接未授权'})
        elif self.headers.get('X-Family-Token')!=TOKEN:
            return self.reply(403,{'error':'连接已更新，请重试当前操作。填写已保留。','code':'csrf_expired','token':TOKEN})
        self.accept_post()
        try:
            n=int(self.headers.get('Content-Length','0'))
            if self.path=='/api/upload':
                self.close_connection=True
                if self.headers.get('Transfer-Encoding'): return self.reply(400,{'error':'上传请求格式不正确'})
                if n>MAX_UPLOAD: return self.reply(413,{'error':'每个文件最多20MB'})
                self.connection.settimeout(30)
                try: attachment=save_upload(self.rfile,n,self.headers.get('X-File-Name',''),self.headers.get('X-Request-Key'))
                # Each refusal says its own reason; the client's key is never echoed back.
                except UploadKeyInvalid: return self.reply(400,{'error':'上传标识格式不正确，本次没有保存。','code':'upload_key_invalid'})
                except UploadKeyConflict: return self.reply(409,{'error':'这个上传标识已对应另一份文件，本次没有保存，原来的原件不变。','code':'upload_key_conflict'})
                except ValueError: return self.reply(400,{'error':'文件为空、文件名不正确或内容与支持的类型不符'})
                return self.reply(200,dict(ok=True,attachment=attachment))
            max_json=2*1024*1024 if path in ('/api/agent/ingest','/api/agent/fragment') else 65536 if path in ('/api/guided/material','/api/goals/action','/api/task/feedback','/api/print/homework/draft','/api/topic/diagnosis/answer') else 20000
            if not 0<n<=max_json: raise ValueError('请求过大或为空')
            if path in ('/api/agent/ingest','/api/agent/fragment'):
                self.close_connection=True
                if self.headers.get('Transfer-Encoding'): return self.reply(400,{'error':'采集请求格式不正确'})
                self.connection.settimeout(30)
            obj=json.loads(self.rfile.read(n))
            if not isinstance(obj,dict): raise ValueError('格式不正确')
            if bridge:
                store=print_store()
                if path=='/api/print/bridge/claim':
                    authorized_printer(obj.get('printer'))
                    return self.reply(200,dict(job=store.claim(obj.get('bridge_id'),obj.get('printer'),obj.get('request_key'))))
                if path=='/api/print/bridge/report':
                    claim=obj.get('claim_token')
                    if not isinstance(claim,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',claim): return self.reply(403,{'error':'打印领取凭据无效'})
                    return self.reply(200,dict(job=store.report(obj.get('job_id'),claim,obj.get('status'),obj.get('cups_job_id',''),obj.get('note',''))))
                return self.reply(404,{'error':'不存在'})
            if path.startswith('/api/child-access/'):
                return self.reply(200,family_child.parent_action(SimpleNamespace(**globals()),path.removeprefix('/api/child-access/'),obj))
            if path=='/api/motivation/profile':
                return self.reply(200,save_motivation_profile(obj))
            if path=='/api/assistant/ask':
                return self.reply(200,assistant_ask(obj))
            if path=='/api/assistant/confirm':
                return self.reply(200,assistant_confirm(obj))
            if path=='/api/agent/ingest': return self.reply(200,agent_store().ingest(obj))
            if path=='/api/agent/collector/check':
                if obj: raise ValueError('检查请求不需要额外参数')
                return self.reply(200,agent_store().request_collection_check())
            if path=='/api/agent/fragment':
                from family_qq_capture import save_fragment
                return self.reply(200,save_fragment(agent_store(),obj))
            if path=='/api/agent/action': return self.reply(200,family_agent.apply_school_change(SimpleNamespace(**globals()),agent_store(),obj) if obj.get('action')=='school_change' else agent_store().act(obj))
            if path=='/api/record/video/review':
                # Parent-only explicit confirmation or revocation of the listed current observations: no model, no probe, append-only, and it changes no record, task, score or plan. Reading stays GET /api/record/video.
                return self.reply(200,family_task_video.review(SimpleNamespace(**globals()),agent_store(),obj))
            if path=='/api/record/video/transcribe':
                # Parent-only explicit request for one machine transcription of one original of one saved record, returned for review only. The read-only store: no
                # connection or lock is held while ffmpeg or the service runs; at most one ASR request and no retry; no row, file, job, record or receipt is written,
                # so a lost reply is asked for again explicitly. Reading, which extracts and calls nothing, stays GET /api/record/video.
                try: return self.reply(200,family_task_video.transcribe(SimpleNamespace(**globals()),agent_store(read_only=True),obj))
                except sqlite3.OperationalError:  # An absent or old database without the tables: an explicit refusal, no table created, none of the error's text shown.
                    return self.reply(503,dict(error='家庭资料库尚未建立或暂时无法读取，视频转写暂不可用；本次请求未更改任何资料',code='storage_unavailable'))
            if path=='/api/goals/action': return self.reply(200,goal_store().action(obj))
            if path=='/api/agent/message/attachment': return self.reply(200,agent_store().message_attachment(obj,upload_info))
            if path=='/api/agent/message/page': return self.reply(200,agent_store().message_page(obj,upload_info))
            if path=='/api/teachers/profile': return self.reply(200,teacher_store().save_teacher(obj))
            if path=='/api/teachers/observation': return self.reply(200,teacher_store().save_observation(obj))
            if path=='/api/teachers/message': return self.reply(200,teacher_store().save_message_requirement(obj))
            if path=='/api/study/day': return self.reply(200,study_store().save_day(obj))
            if path=='/api/study/item': return self.reply(200,study_store().save_item(obj))
            if path=='/api/study/draft':
                try: return self.reply(200,study_store().draft_report(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
            if path=='/api/study/action': return self.reply(200,study_store().action(obj))
            if path=='/api/guided/state':
                if set(obj)-{'child_id'}: raise family_guided.GuidedError('请只选择要回看的孩子')
                return self.reply(200,guided_store().snapshot(obj.get('child_id')))
            if path=='/api/guided/material': return self.reply(200,guided_store().save_material(obj))
            if path=='/api/guided/action': return self.reply(200,guided_store().action(obj))
            if path=='/api/task/focus': return self.reply(200,family_task_focus.save(SimpleNamespace(**globals()),obj))
            if path=='/api/settings/child': return self.reply(200,settings_store().create_child(obj))
            if path=='/api/settings/sources': return self.reply(200,settings_store().save_sources(obj))
            if path=='/api/settings/model': return self.reply(200,settings_store().save_model(obj))
            if path=='/api/settings/model/test':
                if obj and obj!={'kind':'light'}: raise ValueError('模型连接检查只接收已保存的连接类型，不接收模型名称或家庭资料')
                light=obj.get('kind')=='light'
                try:
                    if light and not family_llm.model_values(DATA).get('light_model'):
                        raise ValueError('尚未保存轻模型；请先保存轻模型名称，再检查连接')
                    result=family_llm._chat_json([dict(role='user',content='Connection test only. Return {"ok":true}.')],
                        dict(type='object',properties=dict(ok=dict(type='boolean')),required=['ok'],additionalProperties=False),
                        'family_light_connection_test' if light else 'family_connection_test',timeout=10,data_path=DATA)
                    if result!={'ok':True}: raise family_llm.LLMDraftError('服务已响应，但返回格式未通过检查')
                    return self.reply(200,dict(ok=True))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
            if path=='/api/profile':
                try: return self.reply(200,dict(profile=save_profile(obj)))
                except ProfileError: raise
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if path=='/api/calendar/timetable/save':
                return self.reply(200,dict(timetable=calendar_store().save_timetable(obj,timetable_uploads)))
            if path=='/api/calendar/timetable/draft':
                try: return self.reply(200,timetable_draft(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
            if path=='/api/calendar/save':
                return self.reply(200,dict(event=calendar_store().save(obj,calendar_review_check)))
            if path=='/api/calendar/occurrence':
                return self.reply(200,dict(event=calendar_store().save_occurrence(obj)))
            if path=='/api/calendar/draft':
                try: return self.reply(200,calendar_draft_from_text(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if path=='/api/reading/feedback':
                try: return self.reply(200,reading_feedback(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except family_reading.ReadingError: raise
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if path=='/api/care/feedback':
                return self.reply(200,save_record(obj,care_only=True))
            if path.startswith('/api/reading/'):
                return self.reply(200,reading_store().mutate(path.removeprefix('/api/reading/'),obj))
            if path=='/api/print/prepare':
                return self.reply(200,dict(preparation=print_store().prepare(obj.get('source'),obj.get('idempotency_key'))))
            if path=='/api/print/homework/catalog':
                try: return self.reply(200,homework_review_catalog(obj))
                except family_llm.LLMDraftError as e: return self.reply(400,dict(error=str(e)))
            if path=='/api/print/homework/draft':
                self.connection.settimeout(160)
                purpose=obj.get('purpose','reference')
                if purpose not in ('reference','review'): raise family_print.PrintError('作业整理用途不正确')
                if purpose=='review' and any(key in obj for key in ('task_id','record_id','expected_created','reference_sources','previous_sources','review_instruction','previous_text')):
                    try: return self.reply(200,homework_review_draft(obj))
                    except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                    except (RecordError,family_print.PrintError): raise
                    except ValueError as e: return self.reply(400,dict(error=str(e)))
                sources=obj.get('question_sources') if 'question_sources' in obj else [obj.get('question_source')]
                if purpose=='reference' and 'task_id' in obj: homework_print_sources(obj)
                images,fingerprint=print_store().images_for_draft(sources,limit=family_llm.MAX_HOMEWORK_REVIEW_IMAGES if purpose=='review' else 4)
                try: draft=family_llm.homework_reference_draft([dict(mime=image['mime'],data=image['data']) for image in images],data_path=DATA,timeout=120,review=purpose=='review')
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                if purpose=='reference' and 'task_id' in obj: homework_print_sources(obj)
                return self.reply(200,dict(draft=draft,question_sha256=fingerprint))
            if path=='/api/print/enqueue':
                authorized_printer(obj.get('printer'),color=obj.get('color','monochrome'),sides=obj.get('sides','one-sided'))
                return self.reply(200,dict(job=print_store().enqueue(obj)))
            if path=='/api/print/homework':
                authorized_printer(obj.get('printer'),color=obj.get('color','monochrome'),sides=obj.get('sides','one-sided'))
                frozen=homework_print_sources(obj,pair=True,freeze=True)
                guard=lambda c:homework_print_sources(obj,pair=True,connection=c,expected=frozen)
                if not homework_print_basis_given(obj):
                    # Without the basis the page read nothing is prepared or queued anew: only a request whose every job is
                    # already queued for this same child, task, originals and settings reads its receipt back.
                    return self.reply(200,dict(jobs=print_store().homework_receipt(obj,frozen['task'],queue_guard=guard,
                        context_sha256=frozen['context_sha256'],source_sha256=frozen['source_sha256'],refusal=PRINT_BASIS_REQUIRED)))
                return self.reply(200,dict(jobs=print_store().homework_pair(obj,frozen['task'],
                    before_queue=lambda:homework_print_sources(obj,pair=True,expected=frozen),
                    queue_guard=guard,
                    context_sha256=frozen['context_sha256'],source_sha256=frozen['source_sha256'])))
            if path=='/api/print/cancel': return self.reply(200,dict(job=print_store().cancel(obj.get('job_id'))))
            if path=='/api/print/received': return self.reply(200,dict(job=print_store().confirm_received(obj.get('job_id'),obj.get('note'))))
            if self.path=='/api/task/feedback': return self.reply(200,save_task_feedback(obj))
            if self.path=='/api/record/task-link': return self.reply(200,link_record_task(obj))
            if self.path=='/api/record/task-create': return self.reply(200,create_record_task(obj))
            if self.path=='/api/task/new':
                try: return self.reply(200,dict(ok=True,task=new_task(obj)))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/transcribe':
                try: return self.reply(200,dict(text=transcribe_material(obj)))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/draft':
                try: return self.reply(200,draft_from_material(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/wrong/review':
                try: return self.reply(200,wrong_review_store().review(obj))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e: return self.reply(400,{'error':str(e),'code':'wrong_review_invalid'})
            if self.path=='/api/wrong/followup':
                try: return self.reply(200,wrong_review_store().followup(obj))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except (ValueError,TypeError) as e: return self.reply(400,{'error':str(e)})
            if self.path=='/api/wrong/annotate':
                self.connection.settimeout(180)
                try: return self.reply(200,wrong_review_store().annotate(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/wrong/read':
                # 记一笔框出的一道题：家长明确点“读这道题”才发一次请求，只回可改草稿，不写任何记录；失败不自动重试。
                self.connection.settimeout(180)
                try: return self.reply(200,wrong_review_store().read_region(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e),code='wrong_read_failed'))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/wrong/correct':
                try: return self.reply(200,wrong_review_store().correct(obj))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
            if self.path=='/api/wrong/save':
                try: return self.reply(200,wrong_review_store().save(obj))
                except family_wrong_review.WrongReviewError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except RecordError as e: return self.reply(e.status,dict(error=str(e),code=e.code,not_saved=e.not_saved,request_known=e.request_known))
            if path in family_photo_batch.ROUTES:
                try: return self.reply(200,family_photo_batch.ROUTES[path](SimpleNamespace(**globals()),obj))
                except family_photo_batch.BatchError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except RecordError as e: return self.reply(e.status,dict(error=str(e),code=e.code,not_saved=e.not_saved,request_known=e.request_known))
            if self.path=='/api/diagnosis/run':
                self.connection.settimeout(150)
                try: return self.reply(200,diagnosis_run(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except family_diagnosis.DiagnosisError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if path in family_taxonomy.ROUTES:
                try: return self.reply(200,family_taxonomy.ROUTES[path](SimpleNamespace(**globals()),obj))
                except family_taxonomy.TaxonomyError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except family_deeptutor.DeepTutorUnavailable as e: return self.reply(503,dict(error=str(e),code='deeptutor_unavailable',not_saved=True))
            if self.path=='/api/wrong/remediate':
                try: return self.reply(200,family_remediation.from_wrong_question(SimpleNamespace(**globals()),obj))
                except family_remediation.RemediationError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except family_guided.GuidedError as e: return self.reply(e.status,dict(error=str(e),code=e.code))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
            if self.path=='/api/ask':
                try: return self.reply(200,ask_family(obj))
                except family_llm.LLMDraftError as e: return self.reply(503,dict(error=str(e)))
                except ValueError as e: return self.reply(400,dict(error=str(e)))
                except (sqlite3.Error,OSError): return self.reply(503,dict(error='查询资料读取失败，请稍后重试；原记录未更改'))
            if self.path=='/api/record': return self.reply(200,save_record(obj))
            elif self.path=='/api/task': return self.reply(200,dict(ok=True,task=save_task(obj)))
            else: return self.reply(404,{'error':'不存在'})
            self.reply(200,{'ok':True})
        except RecordError as e: self.reply(e.status,dict(error=str(e),code=e.code,not_saved=e.not_saved,request_known=e.request_known))
        except (family_print.PrintError,family_reading.ReadingError,family_calendar.CalendarError,ProfileError,TaskError,family_child.ChildError,family_agent.AgentError,family_study.StudyError,family_settings.SettingsError,family_teachers.TeacherError,family_task_focus.FocusError,family_guided.GuidedError,family_motivation.MotivationError,family_assistant.AssistantError) as e: self.reply(e.status,dict(error=str(e),code=e.code))
        except (ValueError,TypeError): self.reply(400,{'error':'输入不完整或格式不正确；完成事项必须填写依据'})
        except (sqlite3.Error,OSError): self.reply(500,{'error':'保存失败，请重试；请保留当前输入'})

if __name__=='__main__':
    connect().close()
    prepare_assets()
    port=int(os.environ.get('PORT','8765'))
    access_config=family_access.read_config(DATA)
    entry=access_config['base_url'] if access_config else ''
    lan=family_access.lan_config(access_config)
    if lan and (urlsplit(lan['base_url']).port or 80)!=port:
        raise SystemExit('局域网入口端口必须与应用端口相同')
    secure=None
    if entry and family_access.tls_entry(entry):
        tls_port=urlsplit(entry).port or 443
        if tls_port==port: raise SystemExit('家庭局域网 HTTPS 端口须与本机应用端口不同：'+entry)
        try: context=family_tls.server_context(DATA)
        except family_tls.TLSError as error: raise SystemExit('家庭局域网 HTTPS 未启动：'+str(error))
        if not family_tls.covers(DATA,urlsplit(entry).hostname):
            print('注意：家庭证书未包含 '+urlsplit(entry).hostname+'，手机会提示证书不匹配；请重新签发',flush=True)
        secure=TLSServer(('0.0.0.0',tls_port),Handler,context)
        threading.Thread(target=secure.serve_forever,daemon=True).start()
    bind='0.0.0.0' if lan or entry and family_access.lan_entry(entry) and not secure else '127.0.0.1'
    print('家庭学习助手 http://127.0.0.1:'+str(port)+('；家庭局域网 HTTPS '+entry if secure else '')+('；家庭局域网 '+lan['base_url'] if lan else ''),flush=True)
    ThreadingHTTPServer((bind,port),Handler).serve_forever()
