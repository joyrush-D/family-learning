"""Runtime paths, environment flags, atomic JSON helpers, and child profile loader.

100% compatible with existing household layout (`家庭运行规则.md`, `private/family.sqlite3`,
`private/model.json`, `private/agent.json`, `private/access.json`).
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


TZ = dt.timezone(dt.timedelta(hours=8))
DOC_FILES = ('家庭运行规则.md', '消息来源.md', '跟踪台账.md', '学习与成长.md')


class ConfigError(ValueError):
    def __init__(self, message, status=400, code='invalid_config'):
        super().__init__(message)
        self.status = status
        self.code = code


class RuntimeConfig:
    """Mutable runtime context (easily isolated in tests without touching live data)."""

    def __init__(self, root=None, data=None):
        self.root = Path(root).resolve() if root else Path(__file__).resolve().parents[2]
        env_data = os.environ.get('FAMILY_DATA')
        self.data = Path(data).resolve() if data else (Path(env_data).resolve() if env_data else self.root / 'private')
        self.db_path = self.data / 'family.sqlite3'
        self.uploads_dir = self.data / 'uploads'
        self.port = int(os.environ.get('PORT', '8765'))
        self.lan_no_login = os.environ.get('FAMILY_LAN_NO_LOGIN', '') == '1'
        self.lan_url = os.environ.get('FAMILY_LAN_URL', '').strip()
        self.asr_url = os.environ.get('FAMILY_ASR_URL', '').strip()
        self.asr_model = os.environ.get('FAMILY_ASR_MODEL', 'base').strip()
        self.child_cookie_path = os.environ.get('FAMILY_CHILD_COOKIE_PATH', '/child/')
        self.child_public_url = os.environ.get('FAMILY_CHILD_PUBLIC_URL', '').strip()
        self.child_secure = os.environ.get('FAMILY_CHILD_SECURE', '') == '1'

    def ensure_dirs(self):
        self.data.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)

    def today(self):
        return dt.datetime.now(TZ).date().isoformat()

    def now_iso(self):
        return dt.datetime.now(TZ).isoformat(timespec='seconds')

    def read_doc(self, name):
        p = self.root / name
        if p.exists() and p.is_file() and not p.is_symlink():
            try:
                return p.read_text(encoding='utf-8')
            except OSError:
                return ''
        return ''


def raw_json_bytes(path, max_bytes=32768):
    path = Path(path)
    if path.is_symlink():
        raise ConfigError('配置不能是符号链接', 409)
    if not path.exists():
        return b''
    if path.stat().st_size > max_bytes:
        raise ConfigError('配置文件过大，请先核对', 409)
    return path.read_bytes()


def json_canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def sha256_hex(data):
    if isinstance(data, str):
        data = data.encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def atomic_write_json(path, value):
    path = Path(path)
    raw_json_bytes(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(json_canonical(value))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _parse_rules_children(text):
    """Parse child profile table from 家庭运行规则.md (exact legacy format compat)."""
    rows = []
    seen = set()
    for line in (text or '').splitlines():
        s = line.strip()
        if not s.startswith('|') or s.startswith('|---') or '---' in s.replace(' ', ''):
            continue
        cells = [c.strip() for c in s.strip('|').split('|')]
        if len(cells) < 2:
            continue
        cid, raw_label = cells[0], cells[1]
        name = raw_label.split('（')[0].strip()
        if not re.fullmatch(r'child-[0-9]+', cid) or not name or cid in seen:
            continue
        seen.add(cid)
        grade = cells[4] if len(cells) >= 5 else (cells[2] if len(cells) >= 3 else '')
        classroom = cells[5] if len(cells) >= 6 else ''
        rows.append(dict(id=cid, name=name, label=raw_label, grade=grade, classroom=classroom))
    return rows


def load_profiles(conn, cfg):
    """Read child profiles from 家庭运行规则.md + SQLite profile_overrides (0-DDL safe)."""
    base = _parse_rules_children(cfg.read_doc('家庭运行规则.md'))
    by_id = {p['id']: dict(p) for p in base}
    order = [p['id'] for p in base]
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'profile_overrides' in tables:
        for r in conn.execute('SELECT child_id, name, grade, classroom, version FROM profile_overrides ORDER BY child_id'):
            cid = r['child_id']
            if cid not in by_id:
                order.append(cid)
                by_id[cid] = dict(id=cid, name=r['name'], grade=r['grade'], classroom=r['classroom'])
            else:
                if r['name']:
                    by_id[cid]['name'] = r['name']
                if r['grade']:
                    by_id[cid]['grade'] = r['grade']
                if r['classroom']:
                    by_id[cid]['classroom'] = r['classroom']
    return [by_id[cid] for cid in order]


def name_to_child_id(conn, cfg):
    """Map current and historical child names/aliases -> child_id (0-DDL safe)."""
    children = load_profiles(conn, cfg)
    mapping = {p['name']: p['id'] for p in children}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'profile_aliases' in tables:
        for r in conn.execute('SELECT alias, child_id FROM profile_aliases'):
            mapping.setdefault(r['alias'], r['child_id'])
    return children, mapping
