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


def learning_snapshot(conn, child, today, root=None):
    """Build read-only learning snapshot: wrong items + knowledge cards + calendar status + FSRS priority + progress.

    Queries parent records and ALL linked followups separately so >200 rows never truncate FSRS history.
    Zero '%' mastery, zero '已掌握', zero '粗心' labels, strictly 0-DDL.
    """
    if not table_exists(conn, 'records'):
        return dict(wrong=[], progress=[], priority_focus=[], tag_summary={}, counts=dict(wrong=0, progress=0, due_priority=0))

    from ..assistant import scaffolds as scaff_mod

    raw_parents = conn.execute(
        '''SELECT id, child, day, category, subject, title, note, source, attachments,
                  created, related_record_id, followup_kind, assistance, practice_relation
           FROM records WHERE child=? AND related_record_id IS NULL
           ORDER BY day DESC, id DESC LIMIT 300''',
        (child['name'],),
    ).fetchall()
    parents = []
    for r in raw_parents:
        d = dict(r)
        try:
            d['attachments'] = json.loads(d.get('attachments') or '[]')
        except (ValueError, TypeError):
            d['attachments'] = []
        parents.append(d)

    parent_ids = [r['id'] for r in parents if isinstance(r.get('id'), int)]
    followups_by_wrong = {}
    if parent_ids:
        ph = ','.join('?' for _ in parent_ids)
        frows = conn.execute(
            f'''SELECT id, child, day, category, subject, title, note, source, attachments,
                       created, related_record_id, followup_kind, assistance, practice_relation
                FROM records WHERE child=? AND related_record_id IN ({ph})
                ORDER BY day ASC, id ASC''',
            (child['name'], *parent_ids),
        ).fetchall()
        for fr in frows:
            fd = dict(fr)
            followups_by_wrong.setdefault(fd['related_record_id'], []).append(fd)

    # Optional legacy topic_retries table lookup (0-DDL)
    retries_by_record = {}
    if parent_ids and table_exists(conn, 'topic_retries'):
        cols = {r[1] for r in conn.execute('PRAGMA table_info(topic_retries)')}
        if {'record_id', 'outcome', 'created_at'}.issubset(cols):
            ph = ','.join('?' for _ in parent_ids)
            rrows = conn.execute(
                f'SELECT record_id, outcome, created_at FROM topic_retries WHERE record_id IN ({ph}) ORDER BY created_at ASC',
                parent_ids,
            ).fetchall()
            for rr in rrows:
                retries_by_record.setdefault(rr['record_id'], []).append(dict(rr))

    all_att_ids = [aid for r in parents for aid in (r.get('attachments') or [])]
    uploads_map = list_uploads_map(conn, all_att_ids) if all_att_ids and table_exists(conn, 'uploads') else {}

    # Read-only lookup of scheduled family calendar reviews & latest practice verdict/hints per record_id (0-DDL)
    cal_by_rec = {}
    if child.get('id') and table_exists(conn, 'calendar_events'):
        cols = {r[1] for r in conn.execute('PRAGMA table_info(calendar_events)')}
        if 'review' in cols:
            for er in conn.execute(
                "SELECT id, title, day, status, review, child_ids FROM calendar_events "
                "WHERE review<>'{}' AND status NOT IN ('completed','cancelled') ORDER BY day ASC"
            ):
                try:
                    cids = json.loads(er['child_ids'] or '[]')
                    rev = json.loads(er['review'] or '{}')
                except (ValueError, TypeError):
                    continue
                rid = rev.get('record_id')
                if child['id'] in cids and isinstance(rid, int) and rid not in cal_by_rec:
                    cal_by_rec[rid] = {'id': er['id'], 'day': er['day'], 'title': er['title']}

    pset_by_rec = {}
    if child.get('id') and table_exists(conn, 'practice_sets'):
        for pr in conn.execute(
            'SELECT id, record_id, day, status, items_json, child_responses_json FROM practice_sets '
            'WHERE child_id=? AND record_id IS NOT NULL ORDER BY created_at DESC LIMIT 80',
            (child['id'],),
        ):
            rid = pr['record_id']
            if rid in pset_by_rec:
                continue
            try:
                resps = json.loads(pr['child_responses_json'] or '{}')
            except (ValueError, TypeError):
                resps = {}
            hints_n = sum(
                int(v.get('hints_used') or 0)
                for k, v in resps.items()
                if not str(k).startswith('_') and isinstance(v, dict)
            )
            prev = resps.get('_parent_review') if isinstance(resps.get('_parent_review'), dict) else {}
            pset_by_rec[rid] = {
                'practice_set_id': pr['id'],
                'day': pr['day'],
                'status': pr['status'],
                'verdict': str(prev.get('verdict') or ''),
                'verdict_label': str(prev.get('label') or ''),
                'hints_used': hints_n,
            }

    wrong_items = []
    progress_items = []
    for r in parents:
        is_wrong = WRONG_SOURCE in (r.get('source') or '') or str(r.get('title') or '').startswith('错题：')
        att_objs = [uploads_map[a] for a in r.get('attachments') or [] if a in uploads_map]
        raw_subj = str(r.get('subject') or '').strip()
        display_subj = tags.normalize_subject(raw_subj) or raw_subj or '科目待定'
        if is_wrong:
            fups = followups_by_wrong.get(r['id'], [])
            rts = retries_by_record.get(r['id'], [])
            plan = fsrs.schedule_wrong(r, followups=fups, retries=rts, today=today)
            item_tags = tags.extract_tags(display_subj, r.get('title', ''), r.get('note', ''))
            kc = scaff_mod.knowledge_card_for_record(display_subj, r.get('title', ''), r.get('note', ''), root=root)
            wrong_items.append(dict(
                id=r['id'],
                day=r['day'],
                subject=display_subj,
                title=r['title'],
                note=r['note'],
                attachments=att_objs,
                tags=[t['name'] for t in item_tags],
                followup_count=len(fups),
                review_plan=plan,
                knowledge_card=kc,
                calendar_review=cal_by_rec.get(r['id']),
                last_practice=pset_by_rec.get(r['id']),
            ))
        else:
            progress_items.append(dict(
                id=r['id'],
                day=r['day'],
                category=r.get('category') or '学习进展',
                subject=display_subj,
                title=r['title'],
                note=r['note'],
                attachments=att_objs,
            ))

    priority_focus = sorted(
        [w for w in wrong_items if w.get('review_plan') is not None],
        key=lambda w: (-(w['review_plan'].get('urgency') or 0), w['day'], w['id']),
    )[:8]

    tag_summary = tags.summarize_by_subject([
        dict(
            subject=w['subject'],
            tags=[dict(name=t) for t in w['tags']],
            review_plan=w['review_plan'],
            record_id=w['id'],
        )
        for w in wrong_items
    ])

    due_total = sum(1 for w in wrong_items if (w.get('review_plan') or {}).get('due_now'))

    return dict(
        wrong=wrong_items,
        progress=progress_items,
        priority_focus=priority_focus,
        tag_summary=tag_summary,
        counts=dict(wrong=len(wrong_items), progress=len(progress_items), due_priority=due_total),
    )


def due_fsrs_items(learning_snap, limit=6):
    """Project FSRS due-now wrong questions for Today's 10-minute review pack (0-DDL)."""
    items = []
    for w in (learning_snap or {}).get('wrong') or []:
        plan = w.get('review_plan') or {}
        if not plan.get('due_now'):
            continue
        items.append(dict(
            record_id=w['id'],
            subject=w['subject'],
            title=w['title'],
            day=w['day'],
            stage_label=plan.get('stage_label', '建议今日复测'),
            reason=plan.get('reason', ''),
            urgency=int(plan.get('urgency') or 0),
            next_review_on=plan.get('next_review_on', ''),
            overdue_days=int(plan.get('overdue_days') or 0),
        ))
    items.sort(key=lambda x: (-x['urgency'], -x['overdue_days'], x['record_id']))
    return items[:int(limit)]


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


def upcoming_family_reviews(conn, child_id, today, horizon_days=21):
    """Read-only list of upcoming scheduled family review calendar events (`day > today`, 0-DDL)."""
    if not child_id or not table_exists(conn, 'calendar_events'):
        return []
    cols = {r[1] for r in conn.execute('PRAGMA table_info(calendar_events)')}
    if 'review' not in cols:
        return []
    end_day = (dt.date.fromisoformat(today) + dt.timedelta(days=int(horizon_days))).isoformat()
    rows = conn.execute(
        "SELECT id, version, child_ids, title, category, day, start_time, end_time, location, note, status, review "
        "FROM calendar_events WHERE review<>'{}' AND status NOT IN ('completed','cancelled') AND repeat='none' "
        "AND day>? AND day<=? ORDER BY day ASC, start_time ASC, id ASC",
        (today, end_day),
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
        out.append(dict(
            id=e['id'], version=e['version'], child_ids=cids, title=e['title'],
            category=e['category'], day=e['day'],
            start_time=e['start_time'], end_time=e['end_time'],
            location=e['location'], note=str(e['note'] or '')[:600],
            status=e['status'], review=rev,
        ))
    return out


def schedule_family_review_on_calendar(cfg, child, *, record_id, title, next_day, note='', verdict_label=''):
    """Create or idempotently update one family review entry in `calendar_events` linked to `record_id`."""
    if not isinstance(record_id, int) or record_id <= 0:
        return None
    target_day = _valid_day(next_day, cfg.today())
    eid = hashlib.sha256(f'family-review:{child["id"]}:{record_id}'.encode('utf-8')).hexdigest()[:32]
    basis = hashlib.sha256(f'{child["id"]}:{record_id}:{target_day}:{verdict_label}'.encode('utf-8')).hexdigest()

    existing_ver = 0
    conn = open_read_only(cfg.db_path)
    if conn is not None:
        try:
            if table_exists(conn, 'calendar_events'):
                row = conn.execute('SELECT version FROM calendar_events WHERE id=?', (eid,)).fetchone()
                if row is not None:
                    existing_ver = int(row['version'])
        finally:
            conn.close()

    from . import calendar as cal_mod
    from ...core.db import open_rw
    from ...core.config import load_profiles

    def _connect():
        return open_rw(cfg.db_path)

    def _profiles():
        c = _connect()
        try:
            return load_profiles(c, cfg)
        finally:
            c.close()

    clean_t = str(title or '错题复测').removeprefix('错题：').strip()[:80]
    cal_title = f'家庭复习：{clean_t}'[:120]
    cal_note = '\n'.join(x for x in (verdict_label, str(note or '').strip()) if x)[:800]
    store = cal_mod.Store(_connect, _profiles, cfg.data)
    payload = dict(
        id=eid,
        version=existing_ver,
        child_ids=[child['id']],
        title=cal_title,
        category='study',
        day=target_day,
        start_time='19:00',
        end_time='19:15',
        location='',
        note=cal_note,
        status='confirmed',
        repeat='none',
        until='',
    )
    if existing_ver == 0:
        payload['review'] = dict(
            child_id=child['id'],
            record_id=int(record_id),
            topic_id='',
            task_id='',
            basis=basis,
        )
    saved = store.save(payload, review_check=lambda c, r: None)
    return dict(ok=True, event_id=saved['id'], day=target_day, title=cal_title)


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
        c = _connect()
        try:
            return load_profiles(c, cfg)
        finally:
            c.close()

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
