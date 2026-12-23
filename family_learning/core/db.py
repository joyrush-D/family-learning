"""SQLite connection management with strict 0-DDL read-only mode and 48-table compatibility.

Never drops or alters existing household tables.
"""
from contextlib import contextmanager
from pathlib import Path
import sqlite3


def wal_safe_sqlite(version=None):
    v = tuple(version or sqlite3.sqlite_version_info)
    return v >= (3, 51, 3) or (3, 50, 7) <= v < (3, 51, 0) or (3, 44, 6) <= v < (3, 45, 0)


def durable_sqlite(conn, enter_wal=False):
    """Enforce synchronous=FULL and safe WAL handling (exact legacy durability guard)."""
    try:
        mode = conn.execute('PRAGMA journal_mode').fetchone()[0].lower()
        if wal_safe_sqlite():
            if enter_wal and mode != 'wal':
                try:
                    conn.execute('PRAGMA journal_mode=WAL')
                except sqlite3.OperationalError:
                    pass
        elif mode == 'wal':
            try:
                mode = conn.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower()
            except sqlite3.OperationalError:
                pass
            if mode == 'wal':
                raise sqlite3.OperationalError(
                    f'SQLite {sqlite3.sqlite_version} lacks the WAL-reset fix and DB is in WAL mode'
                )
        conn.execute('PRAGMA synchronous=FULL')
        return conn
    except BaseException:
        conn.close()
        raise


def open_read_only(db_path):
    """Open an existing SQLite DB in strict URI read-only mode (guarantees 0-DDL & 0-byte mutation)."""
    p = Path(db_path)
    if not p.is_file():
        return None
    conn = sqlite3.connect(f'file:{p}?mode=ro', uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=15000')
    return conn


def open_rw(db_path, enter_wal=True):
    """Open SQLite DB for read/write with durability guards."""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=15000')
    return durable_sqlite(conn, enter_wal=enter_wal)


@contextmanager
def tx(db_path, immediate=False):
    """Managed SQLite transaction (BEGIN IMMEDIATE for writers)."""
    conn = open_rw(db_path)
    try:
        conn.execute('BEGIN IMMEDIATE' if immediate else 'BEGIN')
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def table_exists(conn, name):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def existing_tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


_SCHEMA_STATEMENTS = (
    '''CREATE TABLE IF NOT EXISTS parent_sessions (
        hash TEXT PRIMARY KEY, expires INTEGER NOT NULL, config_hash TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS profile_overrides (
        child_id TEXT PRIMARY KEY, name TEXT NOT NULL, grade TEXT NOT NULL,
        classroom TEXT NOT NULL, version INTEGER NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS profile_aliases (
        alias TEXT PRIMARY KEY, child_id TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS profile_history (
        child_id TEXT NOT NULL, version INTEGER NOT NULL, previous TEXT NOT NULL,
        current TEXT NOT NULL, reason TEXT NOT NULL, changed TEXT NOT NULL,
        PRIMARY KEY(child_id, version))''',
    '''CREATE TABLE IF NOT EXISTS uploads (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL,
        mime TEXT NOT NULL, created TEXT NOT NULL, request_key TEXT)''',
    '''CREATE TABLE IF NOT EXISTS records (
        id INTEGER PRIMARY KEY, child TEXT, day TEXT, category TEXT, subject TEXT,
        title TEXT, note TEXT, source TEXT, score REAL, total REAL, created TEXT,
        attachments TEXT NOT NULL DEFAULT '[]', related_record_id INTEGER,
        followup_kind TEXT NOT NULL DEFAULT '', assistance TEXT NOT NULL DEFAULT '',
        practice_relation TEXT NOT NULL DEFAULT '', comparison_note TEXT NOT NULL DEFAULT '',
        care_choice TEXT NOT NULL DEFAULT '', care_review_on TEXT NOT NULL DEFAULT '',
        request_key TEXT NOT NULL DEFAULT '', request_hash TEXT NOT NULL DEFAULT '',
        transcript TEXT NOT NULL DEFAULT '', transcript_state TEXT NOT NULL DEFAULT '',
        linked_task_id TEXT NOT NULL DEFAULT '', linked_task_at TEXT NOT NULL DEFAULT '',
        review_output_ids TEXT)''',
    '''CREATE TABLE IF NOT EXISTS revisions (
        id INTEGER PRIMARY KEY, record_id INTEGER, previous TEXT, changed TEXT)''',
    '''CREATE TABLE IF NOT EXISTS manual_tasks (
        id TEXT PRIMARY KEY, child TEXT NOT NULL, title TEXT NOT NULL, due TEXT NOT NULL,
        original_status TEXT NOT NULL, source TEXT NOT NULL, action TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS task_updates (
        id TEXT PRIMARY KEY, status TEXT, note TEXT, updated TEXT)''',
    '''CREATE TABLE IF NOT EXISTS task_history (
        id INTEGER PRIMARY KEY, task_id TEXT, status TEXT, note TEXT, updated TEXT)''',
    '''CREATE TABLE IF NOT EXISTS calendar_events (
        id TEXT PRIMARY KEY, version INTEGER NOT NULL CHECK(version>0),
        child_ids TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL,
        day TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
        location TEXT NOT NULL, note TEXT NOT NULL, status TEXT NOT NULL,
        repeat TEXT NOT NULL, until TEXT NOT NULL, last_request_hash TEXT NOT NULL,
        created TEXT NOT NULL, updated TEXT NOT NULL,
        repeat_days TEXT NOT NULL DEFAULT '[]', extra_times TEXT NOT NULL DEFAULT '[]',
        occurrence TEXT NOT NULL DEFAULT '{}', review TEXT NOT NULL DEFAULT '{}')''',
    '''CREATE TABLE IF NOT EXISTS calendar_timetables (
        id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL,
        last_request_hash TEXT NOT NULL, updated TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS agent_sources (
        id TEXT PRIMARY KEY, binding TEXT NOT NULL, cursor TEXT NOT NULL,
        last_attempt TEXT NOT NULL DEFAULT '', last_success TEXT NOT NULL DEFAULT '',
        last_message_time TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
        receipt TEXT NOT NULL DEFAULT '', unread_count INTEGER NOT NULL DEFAULT 0,
        check_request TEXT NOT NULL DEFAULT '{}', error_code TEXT NOT NULL DEFAULT '',
        fail_count INTEGER NOT NULL DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS agent_messages (
        source_id TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL,
        processed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(source_id, id))''',
    '''CREATE TABLE IF NOT EXISTS agent_message_attachments (
        source_id TEXT NOT NULL, message_id TEXT NOT NULL, upload_id TEXT NOT NULL,
        PRIMARY KEY(source_id, message_id, upload_id))''',
    '''CREATE TABLE IF NOT EXISTS agent_pdf_material (
        source_id TEXT NOT NULL, message_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
        first_page INTEGER NOT NULL, pages TEXT NOT NULL, page_count INTEGER NOT NULL,
        payload TEXT NOT NULL, updated TEXT NOT NULL,
        PRIMARY KEY(source_id, message_id, fingerprint, first_page))''',
    '''CREATE TABLE IF NOT EXISTS agent_items (
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL, child_id TEXT NOT NULL, kind TEXT NOT NULL,
        title TEXT NOT NULL, body TEXT NOT NULL, evidence TEXT NOT NULL, due TEXT NOT NULL,
        care_id TEXT NOT NULL DEFAULT '', record_id INTEGER, state TEXT NOT NULL DEFAULT 'pending',
        created TEXT NOT NULL, updated TEXT NOT NULL, task_id TEXT NOT NULL DEFAULT '',
        plan TEXT NOT NULL DEFAULT '{}')''',
    '''CREATE TABLE IF NOT EXISTS agent_item_events (
        id INTEGER PRIMARY KEY, item_id TEXT NOT NULL, at TEXT NOT NULL,
        kind TEXT NOT NULL, actor TEXT NOT NULL, before TEXT NOT NULL DEFAULT '',
        after TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        prev_updated TEXT NOT NULL DEFAULT '')''',
    '''CREATE TABLE IF NOT EXISTS agent_jobs (
        id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        next_try TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
        done INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
        retry_at TEXT NOT NULL DEFAULT '')''',
    '''CREATE TABLE IF NOT EXISTS agent_runtime (
        id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL,
        last_run TEXT NOT NULL, last_error TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS child_invites (
        hash TEXT PRIMARY KEY, child_id TEXT NOT NULL, expires INTEGER NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS child_sessions (
        hash TEXT PRIMARY KEY, child_id TEXT NOT NULL, expires INTEGER NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS child_study_access (
        child_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))''',
    '''CREATE TABLE IF NOT EXISTS study_items (
        id TEXT PRIMARY KEY, child_id TEXT NOT NULL, day TEXT NOT NULL, task_id TEXT NOT NULL,
        title TEXT NOT NULL, subject TEXT NOT NULL, planned_minutes REAL,
        elapsed_seconds REAL NOT NULL DEFAULT 0, running_since TEXT,
        status TEXT NOT NULL DEFAULT 'ready', result TEXT NOT NULL DEFAULT '',
        assistance TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', record_id INTEGER,
        record_hash TEXT NOT NULL DEFAULT '', time_source TEXT NOT NULL DEFAULT '',
        time_needs_review INTEGER NOT NULL DEFAULT 0, task_completion_note TEXT NOT NULL DEFAULT '',
        version INTEGER NOT NULL, creation_hash TEXT NOT NULL,
        last_request_key TEXT NOT NULL, last_request_hash TEXT NOT NULL,
        result_actor TEXT NOT NULL DEFAULT 'parent', report TEXT NOT NULL DEFAULT '{}',
        UNIQUE(child_id, day, task_id))''',
    '''CREATE TABLE IF NOT EXISTS llm_usage_ledger (
        id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, task TEXT NOT NULL,
        model TEXT NOT NULL, reported_model TEXT, protocol TEXT NOT NULL,
        state TEXT NOT NULL, elapsed_ms INTEGER,
        input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER)''',
    '''CREATE TABLE IF NOT EXISTS child_motivation_profiles (
        child_id TEXT PRIMARY KEY,
        curiosity_style TEXT NOT NULL DEFAULT 'why_first',
        structure_need TEXT NOT NULL DEFAULT 'step_by_step',
        social_energy TEXT NOT NULL DEFAULT 'teach_back',
        sensitivity_care TEXT NOT NULL DEFAULT 'gentle_start',
        autonomy_pick TEXT NOT NULL DEFAULT '自由阅读',
        updated_at TEXT NOT NULL DEFAULT '',
        version INTEGER NOT NULL DEFAULT 1)''',
    '''CREATE TABLE IF NOT EXISTS child_motivation_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        child_id TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
        mood TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
        item_id TEXT NOT NULL DEFAULT '', request_key TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL)''',
    '''CREATE INDEX IF NOT EXISTS idx_motivation_events_child_day
        ON child_motivation_events(child_id, day, id)''',
    '''CREATE UNIQUE INDEX IF NOT EXISTS idx_motivation_events_req
        ON child_motivation_events(child_id, request_key) WHERE request_key <> '' ''',
    '''CREATE TABLE IF NOT EXISTS practice_sets (
        id TEXT PRIMARY KEY,
        child_id TEXT NOT NULL,
        record_id INTEGER,
        subject TEXT NOT NULL DEFAULT '科目待定',
        title TEXT NOT NULL,
        day TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'assigned',
        items_json TEXT NOT NULL,
        child_responses_json TEXT NOT NULL DEFAULT '{}',
        source_uploads_json TEXT NOT NULL DEFAULT '[]',
        request_key TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)''',
    '''CREATE UNIQUE INDEX IF NOT EXISTS idx_practice_sets_req
        ON practice_sets(child_id, request_key) WHERE request_key <> '' ''',
)

_REQUIRED_TABLES = frozenset((
    'parent_sessions', 'profile_overrides', 'profile_aliases', 'profile_history',
    'uploads', 'records', 'revisions', 'manual_tasks', 'task_updates', 'task_history',
    'calendar_events', 'calendar_timetables', 'agent_sources', 'agent_messages',
    'agent_message_attachments', 'agent_pdf_material', 'agent_items', 'agent_item_events',
    'agent_jobs', 'agent_runtime', 'child_invites', 'child_sessions', 'child_study_access',
    'study_items', 'llm_usage_ledger', 'child_motivation_profiles',
    'child_motivation_events', 'practice_sets',
))


def ensure_schema(conn):
    """Create missing v2/core tables without EVER calling executescript() (which implicitly COMMITs).

    Fast-paths with zero DDL once all required tables exist, preserving caller BEGIN IMMEDIATE locks.
    """
    present = existing_tables(conn)
    if _REQUIRED_TABLES.issubset(present):
        return
    for stmt in _SCHEMA_STATEMENTS:
        conn.execute(stmt)
