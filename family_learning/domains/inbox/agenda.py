"""Clean read-only (0-DDL) Today & School Notice Projection for one child.

Unifies:
- Live WeChat & QQ auto-extracted notices (`agent_items`) + raw recent messages (`agent_messages`)
- Manual/tracked tasks (`manual_tasks` + `跟踪台账.md` + `task_updates`)
- Due family reviews (`calendar_events`)
- Assigned practice sets (`practice_sets`)
- Implicit motivation / overload guard (`growth/motivation.py`)
- Group collection health alerts (e.g., silent QQ login expiry!)
"""
import json
import re

from ...core.config import load_profiles
from ...core.db import open_read_only, table_exists
from ..growth import camp as camp_mod
from ..growth import motivation
from ..learning import records as rec_mod
from . import store as inbox_store


def _parse_ledger_tasks(text):
    """Parse optional legacy `跟踪台账.md` table rows without touching disk."""
    out = []
    for line in (text or '').splitlines():
        s = line.strip()
        if not s.startswith('|') or '---' in s.replace(' ', ''):
            continue
        cells = [c.strip() for c in s.strip('|').split('|')]
        if len(cells) < 5 or not re.fullmatch(r'[A-Za-z0-9_-]{2,32}', cells[0]):
            continue
        out.append({
            'id': cells[0], 'child': cells[1], 'title': cells[2],
            'due': cells[3], 'original_status': cells[4],
            'source': cells[5] if len(cells) > 5 else '学校通知',
            'action': cells[6] if len(cells) > 6 else '',
        })
    return out


def _subject_from_text(title, body=''):
    hay = f'{title} {body}'
    for subj in ('数学', '语文', '英语', '科学', '道法', '历史', '地理', '生物', '物理', '化学', '音乐', '美术', '体育'):
        if subj in hay:
            return subj
    return '通知'


def parent_day_snapshot(cfg, child_id='', day=''):
    """Strictly read-only (0-DDL) full snapshot for the ultra-clean Parent Web workspace."""
    today = cfg.today()
    target_day = day if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', str(day or '')) else today

    conn = open_read_only(cfg.db_path)
    try:
        children = load_profiles(conn, cfg) if conn is not None else []
        if not children:
            # Fallback to 家庭运行规则.md even before DB exists
            from ...core.config import _parse_rules_children
            children = _parse_rules_children(cfg.read_doc('家庭运行规则.md'))

        child = next((p for p in children if p['id'] == child_id), None) if child_id else (children[0] if children else None)
        health = inbox_store.sources_health(conn, cfg)

        if child is None:
            return {
                'ok': True, 'today': today, 'day': target_day,
                'children': children, 'child': None,
                'tasks': {'open': [], 'done': []},
                'notices': [], 'recent_messages': [],
                'due_reviews': [], 'practice_sets': [],
                'learning': {'wrong': [], 'progress': [], 'priority_focus': [], 'tag_summary': {}, 'counts': {}},
                'motivation': None, 'sources_health': health,
            }

        # 1. Task status overrides
        updates = {}
        if conn is not None and table_exists(conn, 'task_updates'):
            for r in conn.execute('SELECT id, status, note, updated FROM task_updates'):
                updates[r['id']] = dict(r)

        # 2. Collect tasks from manual_tasks + 跟踪台账.md + accepted agent_items
        open_tasks = []
        done_tasks = []
        seen_ids = set()

        def _add_task(tid, title, due, source, action, default_status='待跟进', kind='task', evidence=''):
            if tid in seen_ids:
                return
            seen_ids.add(tid)
            up = updates.get(tid, {})
            st = up.get('status') or default_status
            if st == '已取消':
                return
            overdue = bool(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', str(due or '')) and due < today and st != '已完成')
            item = {
                'id': tid, 'title': title, 'due': due or '', 'source': source or '学校通知',
                'action': action or '', 'status': st, 'overdue': overdue,
                'subject': _subject_from_text(title, action),
                'kind': kind, 'evidence': evidence[:240],
            }
            if st == '已完成':
                done_tasks.append(item)
            else:
                open_tasks.append(item)

        if conn is not None and table_exists(conn, 'manual_tasks'):
            for r in conn.execute('SELECT * FROM manual_tasks WHERE child=? ORDER BY due DESC, id DESC LIMIT 60', (child['name'],)):
                _add_task(r['id'], r['title'], r['due'], r['source'], r['action'], r['original_status'] or '待跟进')

        for r in _parse_ledger_tasks(cfg.read_doc('跟踪台账.md')):
            if r['child'] == child['name']:
                _add_task(r['id'], r['title'], r['due'], r['source'], r['action'], r['original_status'] or '待跟进')

        # 3. Auto-collected WeChat/QQ school notices (`agent_items`)
        pending_notices = []
        if conn is not None and table_exists(conn, 'agent_items'):
            # Accepted recent school tasks
            for r in conn.execute(
                "SELECT id, title, body, evidence, due, kind, state, created, task_id FROM agent_items "
                "WHERE child_id=? AND state='accepted' ORDER BY created DESC LIMIT 30",
                (child['id'],),
            ):
                tid = r['task_id'] or r['id']
                _add_task(tid, r['title'], r['due'], '群通知自动整理', r['body'][:240], '待跟进', kind='school_accepted', evidence=r['evidence'])

            # Pending notices waiting for 1-click accept/dismiss (most recent 15)
            for r in conn.execute(
                "SELECT id, title, body, evidence, due, kind, state, created FROM agent_items "
                "WHERE child_id=? AND state='pending' ORDER BY created DESC LIMIT 15",
                (child['id'],),
            ):
                pending_notices.append({
                    'id': r['id'],
                    'title': r['title'],
                    'body': (r['body'] or '')[:320],
                    'evidence': (r['evidence'] or '')[:220],
                    'due': r['due'] or '',
                    'subject': _subject_from_text(r['title'], r['body'] or ''),
                    'created': (r['created'] or '')[:16].replace('T', ' '),
                })

        # 4. Recent raw WeChat & QQ messages for this child's bound groups (so parent sees live sync!)
        recent_messages = []
        child_sources = {s['id']: s for s in health['sources'] if not s.get('child_id') or s['child_id'] == child['id']}
        if conn is not None and child_sources and table_exists(conn, 'agent_messages'):
            ph = ','.join('?' for _ in child_sources)
            rows = conn.execute(
                f'SELECT source_id, id, payload, processed FROM agent_messages WHERE source_id IN ({ph}) ORDER BY rowid DESC LIMIT 12',
                list(child_sources.keys()),
            ).fetchall()
            for r in rows:
                try:
                    p = json.loads(r['payload'] or '{}')
                except ValueError:
                    continue
                txt = str(p.get('text') or '').strip()
                if not txt:
                    continue
                src_info = child_sources.get(r['source_id'], {})
                recent_messages.append({
                    'source_id': r['source_id'],
                    'platform': src_info.get('platform', 'wechat'),
                    'platform_label': src_info.get('platform_label', '微信群'),
                    'group_name': src_info.get('name', r['source_id']),
                    'sender': str(p.get('sender') or '')[:40],
                    'time': str(p.get('time') or '')[:16].replace('T', ' '),
                    'text': txt[:220],
                })

        # 5. Learning snapshot, due family reviews, assigned practice sets, and implicit motivation
        learning = rec_mod.learning_snapshot(conn, child, today) if conn is not None else {
            'wrong': [], 'progress': [], 'priority_focus': [], 'tag_summary': {}, 'counts': {},
        }
        due_reviews = rec_mod.due_family_reviews(conn, child['id'], target_day, today) if conn is not None else []
        practice_sets = camp_mod.list_practice_sets_parent(conn, child['id']) if conn is not None else []
        raw_recs = rec_mod.list_records_for_child(conn, child['name'], limit=100) if conn is not None else []
        mot_state = motivation.read_state(conn, child['id'], today) if conn is not None else {
            'profile': dict(motivation.DEFAULT_PROFILE), 'today': {}, 'recent': {},
        }
        overdue_n = sum(1 for t in open_tasks if t['overdue'])
        mot_snap = motivation.build_parent_snapshot(
            child, raw_recs, today, mot_state,
            overdue_count=overdue_n, due_review_count=len(due_reviews),
        )
    finally:
        if conn is not None:
            conn.close()

    open_tasks.sort(key=lambda t: (0 if t['overdue'] else 1, t['due'] or '9999-99-99', t['id']))
    return {
        'ok': True,
        'today': today,
        'day': target_day,
        'children': children,
        'child': child,
        'tasks': {'open': open_tasks[:30], 'done': done_tasks[:15]},
        'notices': pending_notices,
        'recent_messages': recent_messages,
        'due_reviews': due_reviews,
        'practice_sets': practice_sets,
        'learning': learning,
        'motivation': mot_snap,
        'sources_health': health,
    }
