"""Child Growth Camp: isolated child session, 1-step mood, assigned practice sets, Socratic hints, Victory Wall.

STRICT ISOLATION & PRIVACY CONTRACT:
- Invite -> HttpOnly Cookie + X-Child-CSRF, strictly scoped to one child_id.
- `parent_reference` in practice sets is ALWAYS stripped before returning to child endpoints.
- Zero leakage of parent private notes, teacher answer keys, sibling data, '%', or '已掌握'.
"""
import datetime as dt
import hashlib
import json
import re
import secrets

from ...core.config import TZ, load_profiles
from ...core.db import ensure_schema, open_read_only, table_exists, tx
from ..learning import records as rec_mod
from . import motivation


COOKIE_NAME = 'family_child_session'
INVITE_TTL = 7 * 24 * 3600
SESSION_TTL = 30 * 24 * 3600


class CampError(ValueError):
    def __init__(self, message, status=400, code='invalid_camp'):
        super().__init__(message)
        self.status = status
        self.code = code


def _digest(token):
    return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()


def create_invite(cfg, child_id):
    """Parent-only: enable child access & issue one-time invite token."""
    now_ts = int(dt.datetime.now(TZ).timestamp())
    token = secrets.token_urlsafe(32)
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        child = next((p for p in load_profiles(conn, cfg) if p['id'] == child_id), None)
        if child is None:
            raise CampError('找不到这个孩子档案', 404, 'child_missing')
        conn.execute('INSERT OR REPLACE INTO child_study_access(child_id, enabled) VALUES (?, 1)', (child_id,))
        conn.execute(
            'INSERT INTO child_invites(hash, child_id, expires) VALUES (?, ?, ?)',
            (_digest(token), child_id, now_ts + INVITE_TTL),
        )
    return dict(ok=True, child_id=child_id, invite=token, path=f'/child/#invite={token}')


def redeem_invite(cfg, token):
    """Exchange a child invite token for an isolated child session cookie secret."""
    if not isinstance(token, str) or len(token) < 16 or len(token) > 200:
        raise CampError('邀请链接无效或已过期', 401, 'invite_invalid')
    now_ts = int(dt.datetime.now(TZ).timestamp())
    h = _digest(token)
    secret = secrets.token_urlsafe(32)
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        row = conn.execute('SELECT child_id, expires FROM child_invites WHERE hash=?', (h,)).fetchone()
        if row is None or int(row['expires']) < now_ts:
            raise CampError('邀请链接无效或已过期，请请家长重新生成', 401, 'invite_invalid')
        child_id = row['child_id']
        conn.execute('DELETE FROM child_invites WHERE hash=?', (h,))
        conn.execute(
            'INSERT INTO child_sessions(hash, child_id, expires) VALUES (?, ?, ?)',
            (_digest(secret), child_id, now_ts + SESSION_TTL),
        )
    return dict(ok=True, child_id=child_id, secret=secret, csrf=csrf_token(secret))


def csrf_token(secret):
    return hashlib.sha256(('child-csrf:' + str(secret or '')).encode('utf-8')).hexdigest()[:32]


def resolve_session(cfg, secret):
    """Resolve child profile from session cookie secret (0-DDL read-only)."""
    if not secret:
        return None
    conn = open_read_only(cfg.db_path)
    if conn is None:
        return None
    try:
        if not table_exists(conn, 'child_sessions'):
            return None
        row = conn.execute('SELECT child_id, expires FROM child_sessions WHERE hash=?', (_digest(secret),)).fetchone()
        if row is None or int(row['expires']) < int(dt.datetime.now(TZ).timestamp()):
            return None
        return next((p for p in load_profiles(conn, cfg) if p['id'] == row['child_id']), None)
    finally:
        conn.close()


def assign_practice_set(cfg, child, *, record_id, subject, title, day, items, uploads=(), request_key=''):
    """Parent-confirmed: create an assigned practice set in `practice_sets` for child's Growth Camp."""
    if not items:
        raise CampError('没有可派发的巩固题')
    now = cfg.now_iso()
    pset_id = 'ps_' + secrets.token_hex(8)
    req_key = str(request_key or '').strip()[:80]
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        if req_key:
            prev = conn.execute(
                'SELECT id FROM practice_sets WHERE child_id=? AND request_key=?',
                (child['id'], req_key),
            ).fetchone()
            if prev is not None:
                return dict(ok=True, practice_set_id=prev['id'], replayed=True)
        conn.execute(
            '''INSERT INTO practice_sets
               (id, child_id, record_id, subject, title, day, status, items_json,
                child_responses_json, source_uploads_json, request_key, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (
                pset_id, child['id'], record_id, str(subject or '科目待定')[:40],
                str(title or '巩固小练习')[:120], day, 'assigned',
                json.dumps(items, ensure_ascii=False), '{}',
                json.dumps(list(uploads or []), ensure_ascii=False),
                req_key, now, now,
            ),
        )
    return dict(ok=True, practice_set_id=pset_id, replayed=False)


def _sanitize_practice_for_child(row):
    """Strip `parent_reference` and internal notes completely before returning to child."""
    try:
        raw_items = json.loads(row['items_json'] or '[]')
    except (ValueError, TypeError):
        raw_items = []
    try:
        responses = json.loads(row['child_responses_json'] or '{}')
    except (ValueError, TypeError):
        responses = {}
    safe_items = []
    done_count = 0
    for it in raw_items:
        qid = str(it.get('id') or '')
        resp = responses.get(qid) if isinstance(responses, dict) else None
        resp = resp if isinstance(resp, dict) else {}
        hints = [motivation.sanitize_child_text(h, 160) for h in (it.get('hints') or []) if str(h).strip()]
        revealed = min(len(hints), max(0, int(resp.get('hints_used') or 0)))
        is_done = bool(resp.get('done'))
        if is_done:
            done_count += 1
        safe_items.append({
            'id': qid,
            'role': it.get('role', 'variant'),
            'role_label': motivation.sanitize_child_text(it.get('role_label') or '练一练', 24),
            'prompt': motivation.sanitize_child_text(it.get('prompt') or '', 500),
            'hints_total': len(hints),
            'revealed_hints': hints[:revealed],
            'answer': str(resp.get('answer') or '')[:500],
            'done': is_done,
        })
    return {
        'id': row['id'],
        'subject': motivation.sanitize_child_text(row['subject'], 24),
        'title': motivation.sanitize_child_text(row['title'], 80),
        'day': row['day'],
        'status': row['status'],
        'done_count': done_count,
        'total_count': len(safe_items),
        'items': safe_items,
    }


def list_practice_sets_parent(conn, child_id, limit=20):
    """Parent view of assigned practice sets (includes parent_reference & child progress, 0-DDL)."""
    if not table_exists(conn, 'practice_sets'):
        return []
    rows = conn.execute(
        'SELECT * FROM practice_sets WHERE child_id=? ORDER BY day DESC, created_at DESC LIMIT ?',
        (child_id, int(limit)),
    ).fetchall()
    out = []
    for r in rows:
        try:
            items = json.loads(r['items_json'] or '[]')
        except (ValueError, TypeError):
            items = []
        try:
            resps = json.loads(r['child_responses_json'] or '{}')
        except (ValueError, TypeError):
            resps = {}
        done_n = sum(1 for it in items if isinstance(resps.get(it.get('id')), dict) and resps[it['id']].get('done'))
        out.append({
            'id': r['id'], 'record_id': r['record_id'], 'subject': r['subject'],
            'title': r['title'], 'day': r['day'], 'status': r['status'],
            'done_count': done_n, 'total_count': len(items),
            'items': items, 'child_responses': resps,
        })
    return out


def child_snapshot(cfg, child):
    """Strictly read-only (0-DDL) & strictly privacy-sanitized Child Growth Camp snapshot."""
    today = cfg.today()
    conn = open_read_only(cfg.db_path)
    if conn is None:
        mot_snap = motivation.build_child_snapshot(child, [], today, {'profile': dict(motivation.DEFAULT_PROFILE), 'today': {}, 'recent': {}})
        return dict(ok=True, today=today, child=child, motivation=mot_snap, practices=[], tasks=[])
    try:
        recs = rec_mod.list_records_for_child(conn, child['name'], limit=100)
        mot_state = motivation.read_state(conn, child['id'], today)
        mot_snap = motivation.build_child_snapshot(child, recs, today, mot_state)

        practices = []
        if table_exists(conn, 'practice_sets'):
            rows = conn.execute(
                "SELECT * FROM practice_sets WHERE child_id=? ORDER BY CASE WHEN status='completed' THEN 1 ELSE 0 END, day DESC, created_at DESC LIMIT 12",
                (child['id'],),
            ).fetchall()
            practices = [_sanitize_practice_for_child(r) for r in rows]

        tasks = []
        if table_exists(conn, 'study_items'):
            srows = conn.execute(
                'SELECT id, day, title, subject, planned_minutes, status FROM study_items WHERE child_id=? AND day=? ORDER BY id',
                (child['id'], today),
            ).fetchall()
            for sr in srows:
                tasks.append({
                    'id': sr['id'], 'day': sr['day'],
                    'title': motivation.sanitize_child_text(sr['title'], 80),
                    'subject': motivation.sanitize_child_text(sr['subject'], 24),
                    'planned_minutes': sr['planned_minutes'] or 10,
                    'status': sr['status'],
                })
    finally:
        conn.close()

    return dict(ok=True, today=today, child=dict(id=child['id'], name=child['name'], grade=child.get('grade', '')),
                motivation=mot_snap, practices=practices, tasks=tasks)


def record_child_event(cfg, child, obj):
    """Record a child mood/pause/help/autonomy event idempotently."""
    today = cfg.today()
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        motivation.record_child_event(conn, child['id'], today, obj)
    return child_snapshot(cfg, child)


def practice_request_hint(cfg, child, practice_set_id, item_id):
    """Reveal one more Socratic micro-hint for one question (never reveals parent_reference)."""
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        row = conn.execute(
            'SELECT * FROM practice_sets WHERE id=? AND child_id=?',
            (practice_set_id, child['id']),
        ).fetchone()
        if row is None:
            raise CampError('找不到这份练习', 404, 'not_found')
        items = json.loads(row['items_json'] or '[]')
        target = next((it for it in items if it.get('id') == item_id), None)
        if target is None:
            raise CampError('找不到这道题', 404, 'not_found')
        resps = json.loads(row['child_responses_json'] or '{}')
        entry = resps.get(item_id) if isinstance(resps.get(item_id), dict) else {}
        max_h = len(target.get('hints') or [])
        entry['hints_used'] = min(max_h, int(entry.get('hints_used') or 0) + 1)
        resps[item_id] = entry
        conn.execute(
            'UPDATE practice_sets SET child_responses_json=?, updated_at=? WHERE id=?',
            (json.dumps(resps, ensure_ascii=False), cfg.now_iso(), practice_set_id),
        )
    return child_snapshot(cfg, child)


def practice_submit_answer(cfg, child, practice_set_id, item_id, answer_text):
    """Save child's attempt for one question; when all items done, light up Victory Wall & FSRS!"""
    ans = str(answer_text or '').replace('\x00', '').strip()[:500]
    if not ans:
        raise CampError('先写下你的想法或答案再点完成哦')
    completed_now = False
    meta = None
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        row = conn.execute(
            'SELECT * FROM practice_sets WHERE id=? AND child_id=?',
            (practice_set_id, child['id']),
        ).fetchone()
        if row is None:
            raise CampError('找不到这份练习', 404, 'not_found')
        items = json.loads(row['items_json'] or '[]')
        if not any(it.get('id') == item_id for it in items):
            raise CampError('找不到这道题', 404, 'not_found')
        resps = json.loads(row['child_responses_json'] or '{}')
        entry = resps.get(item_id) if isinstance(resps.get(item_id), dict) else {}
        entry.update(answer=ans, done=True, updated_at=cfg.now_iso())
        resps[item_id] = entry
        all_done = bool(items) and all(
            isinstance(resps.get(it.get('id')), dict) and resps[it['id']].get('done')
            for it in items
        )
        was_completed = row['status'] == 'completed'
        new_status = 'completed' if all_done else 'in_progress'
        conn.execute(
            'UPDATE practice_sets SET child_responses_json=?, status=?, updated_at=? WHERE id=?',
            (json.dumps(resps, ensure_ascii=False), new_status, cfg.now_iso(), practice_set_id),
        )
        if all_done and not was_completed:
            completed_now = True
            total_hints = sum(int((resps.get(it['id']) or {}).get('hints_used') or 0) for it in items)
            meta = dict(
                record_id=row['record_id'],
                subject=row['subject'],
                title=row['title'],
                assistance='独立尝试' if total_hints == 0 else '轻提示后完成',
            )

    # Record sanitized progress / retest followup so Victory Wall lights up & FSRS updates!
    if completed_now and meta:
        rec_mod.save_record(cfg, child, dict(
            day=cfg.today(),
            category='学习进展',
            subject=meta['subject'],
            title=f'巩固完成：{meta["title"].removeprefix("错题：")}',
            note=f'在成长营地完成了 {len(items)} 道阶梯巩固题（{meta["assistance"]}）。',
            source='孩子成长营地巩固',
            related_record_id=meta['record_id'] if isinstance(meta['record_id'], int) and meta['record_id'] > 0 else None,
            followup_kind='独立复测' if meta['assistance'] == '独立尝试' else '订正练习',
            assistance=meta['assistance'],
            practice_relation='相近的新题或新片段',
            request_key=f'camp-pset-{practice_set_id}',
        ))

    snap = child_snapshot(cfg, child)
    snap['just_completed_set'] = completed_now
    return snap
