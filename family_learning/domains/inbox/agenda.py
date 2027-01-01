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

from ...core import llm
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


_ISO_DAY_RE = re.compile(r'^20\d{2}-\d{2}-\d{2}$')
_EMBEDDED_ISO_RE = re.compile(r'\b(20\d{2}-\d{2}-\d{2})\b')


def _is_iso_day(val):
    s = str(val or '').strip()
    if not _ISO_DAY_RE.fullmatch(s):
        return False
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _resolve_task_day(due, *, source='', created='', updated=''):
    """Return `(iso_due, effective_day)` so non-ISO Chinese text (`无明确截止` / `9月7日`) never sorts >= `2027-01-01`."""
    raw_due = str(due or '').strip()
    if _is_iso_day(raw_due):
        return raw_due, raw_due
    upd_day = str(updated or '').strip()[:10]
    if _is_iso_day(upd_day):
        return '', upd_day
    cre_day = str(created or '').strip()[:10]
    if _is_iso_day(cre_day):
        return '', cre_day
    found = [d for d in _EMBEDDED_ISO_RE.findall(f'{raw_due} {source}') if _is_iso_day(d)]
    if found:
        return '', max(found)
    return '', ''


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
        llm_alert = llm.health_alert(cfg.data, cfg.db_path)
        if llm_alert and llm_alert not in health['alerts']:
            health['alerts'].insert(0, llm_alert)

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

        today_d = dt.date.fromisoformat(today)
        cutoff_48h = (today_d - dt.timedelta(days=2)).isoformat()
        cutoff_7d = (today_d - dt.timedelta(days=7)).isoformat()

        # 1. Task status overrides & linked agent_items timestamps (0-DDL)
        updates = {}
        if conn is not None and table_exists(conn, 'task_updates'):
            for r in conn.execute('SELECT id, status, note, updated FROM task_updates'):
                updates[r['id']] = dict(r)

        item_dates_by_task = {}
        if conn is not None and table_exists(conn, 'agent_items'):
            for r in conn.execute('SELECT id, task_id, created, updated FROM agent_items WHERE child_id=?', (child['id'],)):
                meta_d = (r['created'] or '', r['updated'] or '')
                item_dates_by_task[r['id']] = meta_d
                if r['task_id']:
                    item_dates_by_task[r['task_id']] = meta_d

        # 2. Collect tasks from manual_tasks + 跟踪台账.md + accepted agent_items
        open_tasks = []
        done_tasks = []
        seen_ids = set()

        def _add_task(tid, title, due, source, action, default_status='待跟进', kind='task', evidence='', created='', updated=''):
            if tid in seen_ids:
                return
            seen_ids.add(tid)
            up = updates.get(tid, {})
            st = up.get('status') or default_status
            if st == '已取消':
                return
            linked_cre, linked_upd = item_dates_by_task.get(tid, ('', ''))
            eff_created = created or linked_cre
            eff_updated = up.get('updated') or updated or linked_upd
            iso_due, eff_day = _resolve_task_day(due, source=source, created=eff_created, updated=eff_updated)
            overdue = bool(iso_due and iso_due < today and st != '已完成')
            item = {
                'id': tid, 'title': title, 'due': due or '', 'iso_due': iso_due, 'effective_day': eff_day,
                'source': source or '学校通知', 'action': action or '', 'status': st, 'overdue': overdue,
                'subject': _subject_from_text(title, action),
                'kind': kind, 'evidence': evidence[:240],
            }
            if st == '已完成':
                done_tasks.append(item)
            else:
                open_tasks.append(item)

        if conn is not None and table_exists(conn, 'manual_tasks'):
            for r in conn.execute('SELECT * FROM manual_tasks WHERE child=? ORDER BY rowid DESC LIMIT 120', (child['name'],)):
                _add_task(r['id'], r['title'], r['due'], r['source'], r['action'], r['original_status'] or '待跟进')

        for r in _parse_ledger_tasks(cfg.read_doc('跟踪台账.md')):
            if r['child'] == child['name']:
                _add_task(r['id'], r['title'], r['due'], r['source'], r['action'], r['original_status'] or '待跟进')

        # 3. Auto-collected WeChat/QQ school notices (`agent_items`)
        pending_notices = []
        total_pending_notices = 0
        archived_pending_notices = 0
        if conn is not None and table_exists(conn, 'agent_items'):
            # Accepted school tasks (carry created & updated so old undated items archive cleanly after 7 days)
            for r in conn.execute(
                "SELECT id, title, body, evidence, due, kind, state, created, updated, task_id FROM agent_items "
                "WHERE child_id=? AND state='accepted' ORDER BY updated DESC, created DESC LIMIT 60",
                (child['id'],),
            ):
                tid = r['task_id'] or r['id']
                _add_task(
                    tid, r['title'], r['due'], '群通知自动整理', r['body'][:240], '待跟进',
                    kind='school_accepted', evidence=r['evidence'],
                    created=r['created'] or '', updated=r['updated'] or '',
                )

            all_pending = int(conn.execute(
                "SELECT count(*) FROM agent_items WHERE child_id=? AND state='pending'",
                (child['id'],),
            ).fetchone()[0])
            total_pending_notices = int(conn.execute(
                "SELECT count(*) FROM agent_items WHERE child_id=? AND state='pending' AND created>=?",
                (child['id'], cutoff_7d),
            ).fetchone()[0])
            archived_pending_notices = max(0, all_pending - total_pending_notices)

            # Pending notices waiting for 1-click accept/dismiss (strictly recent 7 days so months-old items never resurface)
            for r in conn.execute(
                "SELECT id, title, body, evidence, due, kind, state, created, plan FROM agent_items "
                "WHERE child_id=? AND state='pending' AND created>=? ORDER BY created DESC LIMIT 25",
                (child['id'], cutoff_7d),
            ):
                try:
                    pmeta = json.loads(r['plan'] or '{}')
                except ValueError:
                    pmeta = {}
                urg = pmeta.get('urgency') if pmeta.get('urgency') in ('urgent', 'week', 'info') else ''
                if not urg:
                    due_s = r['due'] or ''
                    if due_s and due_s <= (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat():
                        urg = 'urgent'
                    elif any(k in (r['title'] + ' ' + (r['body'] or '')) for k in ('明天', '签字', '带回', '考试', '听写', '家长会', '上交')):
                        urg = 'urgent'
                    else:
                        urg = 'week'
                pending_notices.append({
                    'id': r['id'],
                    'title': r['title'],
                    'body': (r['body'] or '')[:320],
                    'evidence': (r['evidence'] or '')[:220],
                    'due': r['due'] or '',
                    'urgency': urg,
                    'source_message_ids': list(pmeta.get('source_message_ids') or []),
                    'subject': _subject_from_text(r['title'], r['body'] or ''),
                    'created': (r['created'] or '')[:16].replace('T', ' '),
                })

        # 4. Recent raw WeChat & QQ messages + attachments + structured 48h digest for this child's bound groups
        recent_messages = []
        child_sources = {s['id']: s for s in health['sources'] if not s.get('child_id') or s['child_id'] == child['id']}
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

        # Build clean stratified WeChat & QQ Digest (urgent -> week -> info; flags unread media attachments cleanly)
        _urg_labels = {'urgent': '🔴 急办/带物', 'week': '🟡 本周安排', 'info': '⚪ 一般知悉'}
        _urg_rank = {'urgent': 0, 'week': 1, 'info': 2}
        recent_notices = [n for n in pending_notices if (n.get('created', '')[:10] >= cutoff_48h) or not n.get('created')]
        digest_highlights = []
        seen_hl = set()
        notice_evidences = []
        covered_msg_ids = set()
        for n in recent_notices[:12]:
            key = re.sub(r'\s+', '', n['title'])[:28]
            if key in seen_hl:
                continue
            seen_hl.add(key)
            covered_msg_ids.update(n.get('source_message_ids') or [])
            notice_evidences.append(re.sub(r'\s+', '', (n.get('evidence') or '') + ' ' + (n.get('title') or '')))
            urg = n.get('urgency') or 'week'
            digest_highlights.append({
                'kind': 'notice', 'id': n['id'], 'subject': n['subject'],
                'urgency': urg, 'urgency_label': _urg_labels.get(urg, '🟡 本周安排'),
                'title': n['title'], 'body': n['body'][:220], 'due': n['due'],
                'time': n['created'], 'channel': '群通知整理', 'attachments': [], 'media_unread': False,
            })

        _noise_kinds = {'sticker', 'emoji', 'recalled', 'system'}
        _chatter_pat = re.compile(r'^(#接龙|收到|好的|谢谢|辛苦|已打卡|打卡|请假|赞|👍|🌹|👌|🙏)')
        _action_cues = ('作业', '通知', '默写', '背诵', '练习', '带回', '签字', '考试', '听写', '上交', '提交', '明天带', '家长会')
        _urgent_cues = ('明天', '今日', '今晚', '签字', '带回', '考试', '听写', '家长会', '上交', '截止')
        unread_media_count = 0

        for m in recent_messages:
            if m['day'] < cutoff_48h and len(digest_highlights) >= 6:
                continue
            if m.get('kind') in _noise_kinds:
                continue
            txt = m['text']
            is_unread_media = (
                not m['attachments']
                and (
                    m.get('kind') in ('image', 'file')
                    or any(tok in txt for tok in ('[image', '[file', '[图片', '[文件', '图片：内容未读取', '文件：内容未读取'))
                )
            )
            if is_unread_media and m['day'] >= cutoff_48h:
                unread_media_count += 1
            if txt.startswith(('[sticker', '[emoji', '[recalled')) and not m['attachments']:
                continue
            if len(txt) < 12 and not m['attachments'] and not is_unread_media:
                continue
            if _chatter_pat.match(txt) and not any(k in txt for k in _action_cues) and not m['attachments'] and not is_unread_media:
                continue
            if any(skip in txt for skip in ('收到', '谢谢老师', '辛苦老师', '好的老师', '老师辛苦')) and len(txt) < 36 and not any(k in txt for k in _action_cues):
                continue
            if m['id'] in covered_msg_ids:
                continue
            compact = re.sub(r'\s+', '', txt)
            if any(compact[:18] and compact[:18] in ev for ev in notice_evidences):
                continue
            key = compact[:28] + '|' + m['time'][:13]
            if key in seen_hl:
                continue
            seen_hl.add(key)
            urg = 'urgent' if any(k in txt for k in _urgent_cues) else ('week' if (any(k in txt for k in _action_cues) or m['attachments'] or is_unread_media) else 'info')
            clean_lines = [
                ln.strip() for ln in txt.splitlines()
                if ln.strip() and not ln.strip().startswith(('[image', '[file', '[图片', '[文件'))
                and '内容未读取，仅保留消息说明' not in ln
            ]
            if clean_lines:
                hl_title = clean_lines[0][:64]
                hl_body = '\n'.join(clean_lines)[:260]
            elif m.get('kind') == 'file' or '[file' in txt or '[文件' in txt:
                hl_title = f'{m["sender"] + "发了" if m["sender"] else "群内"}文件通知（请回群打开原文件）'
                hl_body = ''
            else:
                hl_title = f'{m["sender"] + "发了" if m["sender"] else "群内"}图片通知（请回群查看原图，或截图发给小助手）'
                hl_body = ''
            digest_highlights.append({
                'kind': 'message', 'id': m['id'], 'subject': m['subject'],
                'urgency': urg, 'urgency_label': _urg_labels[urg],
                'title': hl_title,
                'body': hl_body, 'due': '',
                'time': m['time'], 'sender': m['sender'],
                'channel': f'{m["platform_label"]} · {m["group_name"]}',
                'platform': m['platform'],
                'attachments': m['attachments'],
                'media_unread': is_unread_media,
            })
            if len(digest_highlights) >= 14:
                break

        digest_highlights.sort(key=lambda h: (_urg_rank.get(h.get('urgency', 'info'), 2), -(len(h.get('due') or '') > 0), h.get('time') or ''), reverse=False)
        # Keep most recent first within each urgency tier
        digest_highlights.sort(key=lambda h: h.get('time') or '', reverse=True)
        digest_highlights.sort(key=lambda h: _urg_rank.get(h.get('urgency', 'info'), 2))

        digest = {
            'today_message_count': msg_today_count,
            'recent_48h_message_count': msg_48h_count,
            'pending_notice_count': total_pending_notices,
            'archived_pending_notice_count': archived_pending_notices,
            'unread_media_count': unread_media_count,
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

        # 5. Learning snapshot, due/upcoming family reviews (calendar + FSRS projection), assigned practice sets, and implicit motivation
        learning = rec_mod.learning_snapshot(conn, child, today, root=cfg.root) if conn is not None else {
            'wrong': [], 'progress': [], 'priority_focus': [], 'tag_summary': {}, 'counts': {},
        }
        due_reviews = rec_mod.due_family_reviews(conn, child['id'], target_day, today) if conn is not None else []
        upcoming_reviews = rec_mod.upcoming_family_reviews(conn, child['id'], today, horizon_days=21) if conn is not None else []
        due_fsrs = rec_mod.due_fsrs_items(learning, limit=6)
        practice_sets = camp_mod.list_practice_sets_parent(conn, child['id']) if conn is not None else []
        raw_recs = rec_mod.list_records_for_child(conn, child['name'], limit=100) if conn is not None else []
        mot_state = motivation.read_state(conn, child['id'], today) if conn is not None else {
            'profile': dict(motivation.DEFAULT_PROFILE), 'signals': {}, 'recent': {},
        }
        # Separate recent actionable tasks (strict ISO due or effective date >= cutoff_7d) from historical backlog
        recent_open = [t for t in open_tasks if t['effective_day'] and t['effective_day'] >= cutoff_7d]
        older_open = [t for t in open_tasks if not t['effective_day'] or t['effective_day'] < cutoff_7d]
        recent_open.sort(key=lambda t: (0 if t['overdue'] else 1, t['iso_due'] or t['effective_day'] or '9999-99-99', t['id']))
        older_open.sort(key=lambda t: (t['effective_day'] or '0000-00-00', t['id']), reverse=True)

        cal_rec_ids = {(r.get('review') or {}).get('record_id') for r in due_reviews}
        extra_fsrs_due = sum(1 for f in due_fsrs if f['record_id'] not in cal_rec_ids)
        overdue_n = sum(1 for t in recent_open if t['overdue'])
        mot_snap = motivation.build_parent_snapshot(
            child, raw_recs, today, mot_state,
            overdue_count=overdue_n, due_review_count=len(due_reviews) + extra_fsrs_due,
        )
    finally:
        if conn is not None:
            conn.close()

    return {
        'ok': True,
        'today': today,
        'day': target_day,
        'children': children,
        'child': child,
        'tasks': {
            'open': recent_open[:20],
            'older': older_open[:35],
            'older_total': len(older_open),
            'done': done_tasks[:15],
        },
        'digest': digest,
        'notices': pending_notices,
        'recent_messages': recent_messages[:20],
        'due_reviews': due_reviews,
        'upcoming_reviews': upcoming_reviews,
        'due_fsrs': due_fsrs,
        'practice_sets': practice_sets,
        'learning': learning,
        'motivation': mot_snap,
        'sources_health': health,
    }
