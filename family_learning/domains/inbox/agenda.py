"""Clean read-only (0-DDL) Today & School Notice Projection for one child.

Unifies:
- Live WeChat & QQ auto-extracted notices (`agent_items`) + raw recent messages (`agent_messages`)
- Manual/tracked tasks (`manual_tasks` + `跟踪台账.md` + `task_updates`)
- Due family reviews (`calendar_events`)
- Assigned practice sets (`practice_sets`)
- Implicit motivation / overload guard (`growth/motivation.py`)
- Group collection health alerts (e.g., silent QQ login expiry!)
"""
import datetime as dt
import json
import re

from ...core.config import TZ, load_profiles
from ...core.db import open_read_only, table_exists
from ...core.storage import list_uploads_map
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

        # 4. Recent raw WeChat & QQ messages + attachments + structured 48h digest for this child's bound groups
        recent_messages = []
        child_sources = {s['id']: s for s in health['sources'] if not s.get('child_id') or s['child_id'] == child['id']}
        today_d = dt.date.fromisoformat(today)
        cutoff_48h = (today_d - dt.timedelta(days=2)).isoformat()
        cutoff_7d = (today_d - dt.timedelta(days=7)).isoformat()
        msg_today_count = 0
        msg_48h_count = 0
        att_by_msg = {}
        if conn is not None and child_sources and table_exists(conn, 'agent_messages'):
            # Fetch latest 25 messages PER source so a historical backfill on one channel never crowds out today's messages on another.
            rows = []
            for sid in child_sources:
                rows.extend(conn.execute(
                    'SELECT source_id, id, payload, processed FROM agent_messages WHERE source_id=? ORDER BY rowid DESC LIMIT 25',
                    (sid,),
                ).fetchall())
            if rows and table_exists(conn, 'agent_message_attachments'):
                mids = list({r['id'] for r in rows})
                mph = ','.join('?' for _ in mids)
                arows = conn.execute(
                    f'SELECT source_id, message_id, upload_id FROM agent_message_attachments WHERE message_id IN ({mph})',
                    mids,
                ).fetchall()
                all_uids = [ar['upload_id'] for ar in arows]
                umap = list_uploads_map(conn, all_uids) if (all_uids and table_exists(conn, 'uploads')) else {}
                for ar in arows:
                    if ar['upload_id'] in umap:
                        att_by_msg.setdefault((ar['source_id'], ar['message_id']), []).append(umap[ar['upload_id']])

            for r in rows:
                try:
                    p = json.loads(r['payload'] or '{}')
                except ValueError:
                    continue
                txt = str(p.get('text') or '').strip()
                atts = att_by_msg.get((r['source_id'], r['id']), [])
                if not txt and not atts:
                    continue
                src_info = child_sources.get(r['source_id'], {})
                t_str = str(p.get('time') or '')
                day_part = t_str[:10]
                if day_part == today:
                    msg_today_count += 1
                if day_part >= cutoff_48h:
                    msg_48h_count += 1
                recent_messages.append({
                    'id': r['id'],
                    'source_id': r['source_id'],
                    'platform': src_info.get('platform', 'wechat'),
                    'platform_label': src_info.get('platform_label', '微信群'),
                    'group_name': src_info.get('name', r['source_id']),
                    'kind': str(p.get('kind') or 'text').strip().lower(),
                    'sender': str(p.get('sender') or '')[:40],
                    'time': t_str[:16].replace('T', ' '),
                    'day': day_part,
                    'subject': _subject_from_text(txt),
                    'text': txt[:280],
                    'attachments': atts,
                })
            recent_messages.sort(key=lambda m: m.get('time') or '', reverse=True)

        # Build clean WeChat & QQ Digest (today + recent 48h notices + actionable messages, zero sticker/chatter clutter)
        recent_notices = [n for n in pending_notices if (n.get('created', '')[:10] >= cutoff_48h) or not n.get('created')]
        digest_highlights = []
        seen_hl = set()
        notice_evidences = []
        for n in recent_notices[:8]:
            key = re.sub(r'\s+', '', n['title'])[:28]
            if key in seen_hl:
                continue
            seen_hl.add(key)
            notice_evidences.append(re.sub(r'\s+', '', (n.get('evidence') or '') + ' ' + (n.get('title') or '')))
            digest_highlights.append({
                'kind': 'notice', 'id': n['id'], 'subject': n['subject'],
                'title': n['title'], 'body': n['body'][:220], 'due': n['due'],
                'time': n['created'], 'channel': '群通知整理', 'attachments': [],
            })

        _noise_kinds = {'sticker', 'emoji', 'recalled', 'system'}
        _chatter_pat = re.compile(r'^(#接龙|收到|好的|谢谢|辛苦|已打卡|打卡|请假|赞|👍|🌹|👌|🙏)')
        _action_cues = ('作业', '通知', '默写', '背诵', '练习', '带回', '签字', '考试', '听写', '上交', '提交', '明天带', '家长会')

        for m in recent_messages:
            if m['day'] < cutoff_48h and len(digest_highlights) >= 5:
                continue
            if m.get('kind') in _noise_kinds:
                continue
            txt = m['text']
            if txt.startswith(('[sticker', '[emoji', '[recalled')) and not m['attachments']:
                continue
            if len(txt) < 12 and not m['attachments']:
                continue
            if _chatter_pat.match(txt) and not any(k in txt for k in _action_cues) and not m['attachments']:
                continue
            if any(skip in txt for skip in ('收到', '谢谢老师', '辛苦老师', '好的老师', '老师辛苦')) and len(txt) < 36 and not any(k in txt for k in _action_cues):
                continue
            compact = re.sub(r'\s+', '', txt)
            # Avoid showing the raw message right under the AI-extracted notice of the exact same message
            if any(compact[:18] and compact[:18] in ev for ev in notice_evidences):
                continue
            key = compact[:28] + '|' + m['time'][:13]
            if key in seen_hl:
                continue
            seen_hl.add(key)
            digest_highlights.append({
                'kind': 'message', 'id': m['id'], 'subject': m['subject'],
                'title': txt.splitlines()[0][:64],
                'body': txt[:260], 'due': '',
                'time': m['time'], 'sender': m['sender'],
                'channel': f'{m["platform_label"]} · {m["group_name"]}',
                'platform': m['platform'],
                'attachments': m['attachments'],
            })
            if len(digest_highlights) >= 10:
                break

        digest = {
            'today_message_count': msg_today_count,
            'recent_48h_message_count': msg_48h_count,
            'pending_notice_count': len(pending_notices),
            'channels': [
                {
                    'id': s['id'], 'platform': s['platform'], 'platform_label': s['platform_label'],
                    'name': s['name'], 'status': s['status'], 'msg_count': s['msg_count'],
                    'last_message_time': (s.get('last_message_time') or '')[:16].replace('T', ' '),
                    'alert': s.get('alert', ''),
                }
                for s in child_sources.values()
            ],
            'highlights': digest_highlights,
        }

        # 5. Learning snapshot, due family reviews (calendar + FSRS projection), assigned practice sets, and implicit motivation
        learning = rec_mod.learning_snapshot(conn, child, today) if conn is not None else {
            'wrong': [], 'progress': [], 'priority_focus': [], 'tag_summary': {}, 'counts': {},
        }
        due_reviews = rec_mod.due_family_reviews(conn, child['id'], target_day, today) if conn is not None else []
        due_fsrs = rec_mod.due_fsrs_items(learning, limit=6)
        practice_sets = camp_mod.list_practice_sets_parent(conn, child['id']) if conn is not None else []
        raw_recs = rec_mod.list_records_for_child(conn, child['name'], limit=100) if conn is not None else []
        mot_state = motivation.read_state(conn, child['id'], today) if conn is not None else {
            'profile': dict(motivation.DEFAULT_PROFILE), 'signals': {}, 'recent': {},
        }
        cal_rec_ids = {(r.get('review') or {}).get('record_id') for r in due_reviews}
        extra_fsrs_due = sum(1 for f in due_fsrs if f['record_id'] not in cal_rec_ids)
        overdue_n = sum(1 for t in open_tasks if t['overdue'])
        mot_snap = motivation.build_parent_snapshot(
            child, raw_recs, today, mot_state,
            overdue_count=overdue_n, due_review_count=len(due_reviews) + extra_fsrs_due,
        )
    finally:
        if conn is not None:
            conn.close()

    open_tasks.sort(key=lambda t: (0 if t['overdue'] else 1, t['due'] or '9999-99-99', t['id']))
    # Separate recent actionable tasks (due within last 7 days or undated/upcoming) from older historical backlog
    recent_open = [t for t in open_tasks if not t['due'] or t['due'] >= cutoff_7d]
    older_open = [t for t in open_tasks if t['due'] and t['due'] < cutoff_7d]
    return {
        'ok': True,
        'today': today,
        'day': target_day,
        'children': children,
        'child': child,
        'tasks': {'open': recent_open[:20], 'older': older_open[:30], 'done': done_tasks[:15]},
        'digest': digest,
        'notices': pending_notices,
        'recent_messages': recent_messages[:20],
        'due_reviews': due_reviews,
        'due_fsrs': due_fsrs,
        'practice_sets': practice_sets,
        'learning': learning,
        'motivation': mot_snap,
        'sources_health': health,
    }
