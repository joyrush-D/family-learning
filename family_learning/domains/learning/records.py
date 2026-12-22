"""Guarded learning records (wrong questions, progress, followups) + FSRS priority view.

Exact `records` and `revisions` SQLite table compatibility with live household DB.
Never outputs percentage mastery, '已掌握', or '粗心' labels.
"""
import datetime as dt
import hashlib
import json
import re

from ...core.config import TZ, json_canonical
from ...core.db import ensure_schema, open_read_only, table_exists, tx
from ...core.storage import HEX32, list_uploads_map
from . import fsrs, tags


WRONG_SOURCE = '错题照片核对'
CATEGORIES = ('学习进展', '兴趣', '习惯与状态')


class RecordError(ValueError):
    def __init__(self, message, status=400, code='invalid_record'):
        super().__init__(message)
        self.status = status
        self.code = code


def _clean_text(value, limit):
    s = str(value or '').replace('\x00', '').strip()
    return s[:limit]


def _valid_day(day, fallback):
    s = str(day or '').strip()
    if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', s):
        try:
            dt.date.fromisoformat(s)
            return s
        except ValueError:
            pass
    return fallback


def save_record(cfg, child, obj):
    """Create or idempotently replay a learning record (wrong question, progress, or followup)."""
    if not isinstance(obj, dict):
        raise RecordError('记录格式不正确')
    today = cfg.today()
    title = _clean_text(obj.get('title'), 120)
    if not title:
        raise RecordError('请填写记录标题')
    note = _clean_text(obj.get('note'), 4000)
    subject = _clean_text(obj.get('subject') or '科目待定', 40) or '科目待定'
    category = obj.get('category') if obj.get('category') in CATEGORIES else '学习进展'
    day = _valid_day(obj.get('day'), today)
    source = _clean_text(obj.get('source') or '家长网页记录', 80) or '家长网页记录'

    attachments = [
        a for a in (obj.get('attachments') or [])
        if isinstance(a, str) and HEX32.fullmatch(a)
    ][:8]
    related_id = obj.get('related_record_id')
    if related_id is not None:
        if type(related_id) is not int or related_id <= 0:
            raise RecordError('关联错题编号不正确')
    followup_kind = _clean_text(obj.get('followup_kind'), 30)
    assistance = _clean_text(obj.get('assistance'), 30)
    practice_relation = _clean_text(obj.get('practice_relation'), 40)
    req_key = _clean_text(obj.get('request_key'), 80)

    payload_for_hash = dict(
        child=child['name'], day=day, category=category, subject=subject,
        title=title, note=note, source=source, attachments=attachments,
        related_record_id=related_id, followup_kind=followup_kind,
        assistance=assistance, practice_relation=practice_relation,
    )
    req_hash = hashlib.sha256(json_canonical(payload_for_hash)).hexdigest()
    now = dt.datetime.now(TZ).isoformat(timespec='seconds')

    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        if req_key:
            prev = conn.execute(
                'SELECT id, request_hash FROM records WHERE request_key=? AND child=?',
                (req_key, child['name']),
            ).fetchone()
            if prev is not None:
                return dict(ok=True, record_id=prev['id'], replayed=True)

        # Verify attachments exist
        if attachments:
            found = list_uploads_map(conn, attachments)
            attachments = [a for a in attachments if a in found]

        cur = conn.execute(
            '''INSERT INTO records
               (child, day, category, subject, title, note, source, score, total, created,
                attachments, related_record_id, followup_kind, assistance, practice_relation,
                comparison_note, care_choice, care_review_on, request_key, request_hash,
                transcript, transcript_state, linked_task_id, linked_task_at)
               VALUES (?,?,?,?,?,?,?,NULL,NULL,?,?,?,?,?,?,'','','',?,?,'','','','')''',
            (
                child['name'], day, category, subject, title, note, source, now,
                json.dumps(attachments), related_id, followup_kind, assistance,
                practice_relation, req_key, req_hash,
            ),
        )
        rec_id = int(cur.lastrowid)
    return dict(ok=True, record_id=rec_id, replayed=False)


def list_records_for_child(conn, child_name, limit=200):
    """Read raw records for one child (0-DDL safe)."""
    if not table_exists(conn, 'records'):
        return []
    rows = conn.execute(
        '''SELECT id, child, day, category, subject, title, note, source, attachments,
                  created, related_record_id, followup_kind, assistance, practice_relation
           FROM records WHERE child=? ORDER BY day DESC, id DESC LIMIT ?''',
        (child_name, int(limit)),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['attachments'] = json.loads(d.get('attachments') or '[]')
        except (ValueError, TypeError):
            d['attachments'] = []
        out.append(d)
    return out


def learning_snapshot(conn, child, today):
    """Build read-only learning snapshot: wrong items + FSRS priority queue + progress + tags.

    Zero '%' mastery, zero '已掌握', zero '粗心' labels, strictly 0-DDL.
    """
    rows = list_records_for_child(conn, child['name'], limit=200)
    all_att_ids = [aid for r in rows for aid in (r.get('attachments') or [])]
    uploads_map = list_uploads_map(conn, all_att_ids) if all_att_ids and table_exists(conn, 'uploads') else {}

    followups_by_wrong = {}
    for r in rows:
        rid = r.get('related_record_id')
        if rid:
            followups_by_wrong.setdefault(rid, []).append(r)

    wrong_items = []
    progress_items = []
    for r in rows:
        is_wrong = WRONG_SOURCE in (r.get('source') or '') or str(r.get('title') or '').startswith('错题：')
        att_objs = [uploads_map[a] for a in r.get('attachments') or [] if a in uploads_map]
        if is_wrong and not r.get('related_record_id'):
            fups = followups_by_wrong.get(r['id'], [])
            plan = fsrs.schedule_wrong(r, followups=fups, today=today)
            item_tags = tags.extract_tags(r.get('subject', ''), r.get('title', ''), r.get('note', ''))
            wrong_items.append(dict(
                id=r['id'],
                day=r['day'],
                subject=tags.normalize_subject(r.get('subject', '')),
                title=r['title'],
                note=r['note'],
                attachments=att_objs,
                tags=[t['name'] for t in item_tags],
                followup_count=len(fups),
                review_plan=plan,
            ))
        elif not r.get('related_record_id'):
            progress_items.append(dict(
                id=r['id'],
                day=r['day'],
                category=r.get('category') or '学习进展',
                subject=tags.normalize_subject(r.get('subject', '')),
                title=r['title'],
                note=r['note'],
                attachments=att_objs,
            ))

    priority_focus = sorted(
        [w for w in wrong_items if w.get('review_plan') is not None],
        key=lambda w: (-(w['review_plan'].get('priority_score') or 0), w['day'], w['id']),
    )[:8]

    tag_summary = tags.summarize_by_subject([
        dict(subject=w['subject'], tags=[dict(name=t) for t in w['tags']])
        for w in wrong_items
    ])

    return dict(
        wrong=wrong_items,
        progress=progress_items,
        priority_focus=priority_focus,
        tag_summary=tag_summary,
        counts=dict(wrong=len(wrong_items), progress=len(progress_items), due_priority=len([p for p in priority_focus if p['review_plan'].get('due')])),
    )


def due_family_reviews(conn, child_id, day, today):
    """Read-only list of due/overdue family review calendar events for one child (0-DDL)."""
    if not child_id or not table_exists(conn, 'calendar_events'):
        return []
    cols = {r[1] for r in conn.execute('PRAGMA table_info(calendar_events)')}
    if 'review' not in cols:
        return []
    rows = conn.execute(
        "SELECT id, version, child_ids, title, category, day, start_time, end_time, location, note, status, review "
        "FROM calendar_events WHERE review<>'{}' AND status NOT IN ('completed','cancelled') AND repeat='none' "
        "ORDER BY day, start_time, id"
    ).fetchall()
    out = []
    for e in rows:
        try:
            cids = json.loads(e['child_ids'] or '[]')
            rev = json.loads(e['review'] or '{}')
        except (ValueError, TypeError):
            continue
        if child_id not in cids or not isinstance(rev, dict) or not rev.get('record_id'):
            continue
        eday = str(e['day'] or '')
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', eday):
            continue
        if day == today and eday > today:
            continue
        if day != today and eday != day:
            continue
        out.append(dict(
            id=e['id'], version=e['version'], child_ids=cids, title=e['title'],
            category=e['category'], day=eday, overdue=eday < day,
            start_time=e['start_time'], end_time=e['end_time'],
            location=e['location'], note=str(e['note'] or '')[:600],
            status=e['status'], review=rev,
        ))
    return out


def defer_reviews_to_tomorrow(cfg, child, event_ids):
    """Reschedule selected due family review events to tomorrow via guarded calendar store."""
    if not event_ids:
        raise RecordError('今天没有可顺延的到期复习')
    today = cfg.today()
    tomorrow = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()

    conn = open_read_only(cfg.db_path)
    if conn is None:
        return dict(ok=True, deferred=0, next_day=tomorrow)
    try:
        due_map = {x['id']: x for x in due_family_reviews(conn, child['id'], today, today)}
    finally:
        conn.close()

    from . import calendar as cal_mod
    from ...core.db import open_rw
    from ...core.config import load_profiles

    def _connect():
        return open_rw(cfg.db_path)

    def _profiles():
        with _connect() as c:
            return load_profiles(c, cfg)

    store = cal_mod.Store(_connect, _profiles, cfg.data)
    deferred = 0
    for eid in list(event_ids)[:10]:
        ev = due_map.get(eid)
        if not ev:
            continue
        store.save(dict(
            id=ev['id'], version=ev.get('version', 0),
            child_ids=ev.get('child_ids') or [child['id']],
            title=ev['title'], category='study', day=tomorrow,
            start_time=ev.get('start_time', ''), end_time=ev.get('end_time', ''),
            location=ev.get('location', ''), note=ev.get('note', ''),
            status=ev.get('status', 'confirmed'), repeat='none', until='',
        ))
        deferred += 1
    return dict(ok=True, deferred=deferred, next_day=tomorrow)
