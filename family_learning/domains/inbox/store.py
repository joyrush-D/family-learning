"""Inbox storage: exact WeChat/QQ collector plan & ingest API + source health monitoring.

100% compatible with live `private/agent.json`, `agent_sources`, `agent_messages`,
`agent_items`, `manual_tasks`, `task_updates`, `task_history`, and `qq_napcat.py`.
"""
import datetime as dt
import hashlib
import json
import re
import secrets

from ...core.config import TZ, atomic_write_json, json_canonical, load_profiles, raw_json_bytes
from ...core.db import ensure_schema, open_read_only, table_exists, tx


class InboxError(ValueError):
    def __init__(self, message, status=400, code='invalid_inbox'):
        super().__init__(message)
        self.status = status
        self.code = code


_QQ_ERROR_REASONS = {
    'qq_endpoint_disconnected': '本机QQ接口连接中断（NapCat登录可能已过期，需手机QQ扫码授权）',
    'qq_endpoint_refused': '本机QQ接口未监听（请检查 NapCat 容器）',
    'qq_endpoint_auth_rejected': '本机QQ接口鉴权未通过',
    'qq_source_unavailable': 'QQ账号未在线或目标群不可见（需手机QQ扫码）',
    'qq_read_failed': '本机QQ消息读取失败',
}


def load_agent_config(cfg):
    """Load private/agent.json (exact existing format)."""
    p = cfg.data / 'agent.json'
    if not p.exists():
        return {'enabled': False, 'sources': []}
    try:
        obj = json.loads(raw_json_bytes(p, 65536))
        if not isinstance(obj, dict):
            return {'enabled': False, 'sources': []}
        return {'enabled': bool(obj.get('enabled')), 'sources': list(obj.get('sources') or [])}
    except Exception:
        return {'enabled': False, 'sources': []}


def _parse_iso(value):
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(str(value))
        return t if t.tzinfo else t.replace(tzinfo=TZ)
    except ValueError:
        return None


def _binding_json(source):
    return json_canonical([source['platform'], source['child_id']]).decode('utf-8')


def collector_plan(cfg, *, fragment=False):
    """Exact `/api/agent/collector` & `/api/agent/fragment/plan` contract for WeChat & QQ NapCat."""
    config = load_agent_config(cfg)
    sources = []
    conn = open_read_only(cfg.db_path)
    try:
        has_table = conn is not None and table_exists(conn, 'agent_sources')
        for src in config['sources']:
            if not src.get('enabled'):
                continue
            if fragment and src.get('platform') != 'qq':
                continue
            row = conn.execute('SELECT * FROM agent_sources WHERE id=?', (src['id'],)).fetchone() if has_table else None
            check_id = ''
            if row and row['check_request']:
                try:
                    chk = json.loads(row['check_request'])
                    if isinstance(chk, dict) and not chk.get('completed_at'):
                        check_id = chk.get('id', '')
                except ValueError:
                    pass
            sources.append({
                'id': src['id'], 'platform': src['platform'],
                'child_id': src['child_id'], 'name': src['name'],
                'cursor': row['cursor'] if row else src.get('cursor', ''),
                'check_id': check_id,
            })
    finally:
        if conn is not None:
            conn.close()
    return {'enabled': config['enabled'], 'sources': sources}


def ingest(cfg, obj):
    """Exact `POST /api/agent/ingest` contract for WeChat and QQ NapCat collectors."""
    if not isinstance(obj, dict):
        raise InboxError('采集提交结构不正确')
    source_id = str(obj.get('source_id') or '').strip()
    expected = str(obj.get('expected_cursor') or '').strip()
    cursor = str(obj.get('cursor') or '').strip()
    checked_at = str(obj.get('checked_at') or '').strip() or cfg.now_iso()
    latest = str(obj.get('last_message_time') or '').strip()
    error = str(obj.get('error') or '').strip()[:400]
    check_id = str(obj.get('check_id') or '').strip()
    messages = obj.get('messages')
    if not isinstance(messages, list) or len(messages) > 200:
        raise InboxError('每批最多 200 条消息')
    if error and (messages or cursor != expected):
        raise InboxError('采集失败不能提交消息或推进游标')

    clean = []
    seen = set()
    for m in messages:
        if not isinstance(m, dict):
            raise InboxError('消息结构不正确')
        mid = str(m.get('id') or '').strip()
        if not mid or mid in seen:
            raise InboxError('消息编号缺失或重复')
        seen.add(mid)
        row = {
            'id': mid[:160],
            'time': str(m.get('time') or ''),
            'kind': str(m.get('kind') or 'text')[:40],
            'sender': str(m.get('sender') or '')[:200],
            'text': str(m.get('text') or '')[:8000],
            'unread': bool(m.get('unread', True)),
        }
        for opt in ('sender_id', 'message_order'):
            if opt in m and m[opt]:
                row[opt] = str(m[opt])[:160]
        clean.append(row)

    receipt = hashlib.sha256(json_canonical([source_id, expected, cursor, checked_at, latest, clean, bool(error), check_id])).hexdigest()

    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        config = load_agent_config(cfg)
        src = next((s for s in config['sources'] if s.get('id') == source_id and s.get('enabled')), None)
        if not config['enabled'] or src is None:
            raise InboxError('来源未获授权或采集已停用', 403, 'source_disabled')

        prev = conn.execute('SELECT * FROM agent_sources WHERE id=?', (source_id,)).fetchone()
        binding = _binding_json(src)
        current = prev['cursor'] if prev else src.get('cursor', '')
        if prev and prev['receipt'] == receipt:
            return {'ok': True, 'replayed': True, 'inserted': 0, 'cursor': current}
        if current != expected:
            raise InboxError('来源游标已更新，请重新获取游标后采集', 409, 'cursor_conflict')
        if prev is None:
            conn.execute('INSERT INTO agent_sources(id, binding, cursor) VALUES (?,?,?)', (source_id, binding, current))

        inserted = 0
        for row in clean:
            enc = json_canonical(row).decode('utf-8')
            old = conn.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (source_id, row['id'])).fetchone()
            if old is None:
                conn.execute('INSERT INTO agent_messages(source_id, id, payload, processed) VALUES (?,?,?,0)', (source_id, row['id'], enc))
                inserted += 1
                if row['unread']:
                    conn.execute('UPDATE agent_sources SET unread_count=unread_count+1 WHERE id=?', (source_id,))

        if error:
            reason = _QQ_ERROR_REASONS.get(error) or error
            conn.execute(
                'UPDATE agent_sources SET last_attempt=?, error=?, error_code=?, fail_count=fail_count+1, receipt=? WHERE id=?',
                (checked_at, reason + '；本次未同步新消息，上次成功记录保留。', error[:60], receipt, source_id),
            )
        else:
            conn.execute(
                'UPDATE agent_sources SET cursor=?, last_attempt=?, last_success=?, last_message_time=?, error=?, error_code=?, fail_count=0, receipt=? WHERE id=?',
                (cursor, checked_at, checked_at, latest or (prev['last_message_time'] if prev else ''), '', '', receipt, source_id),
            )
    return {'ok': True, 'replayed': False, 'inserted': inserted, 'cursor': current if error else cursor}


def sources_health(conn, cfg):
    """Read-only health summary of all configured WeChat & QQ groups with automatic staleness alerts (0-DDL)."""
    config = load_agent_config(cfg)
    now = dt.datetime.now(TZ)
    by_id = {}
    msg_counts = {}
    if conn is not None and table_exists(conn, 'agent_sources'):
        for r in conn.execute('SELECT * FROM agent_sources'):
            by_id[r['id']] = dict(r)
    if conn is not None and table_exists(conn, 'agent_messages'):
        for r in conn.execute('SELECT source_id, count(*) AS n FROM agent_messages GROUP BY source_id'):
            msg_counts[r['source_id']] = int(r['n'])

    items = []
    alerts = []
    # Include both agent.json sources and any DB sources (for clean test/read compatibility)
    seen = set()
    ordered = list(config['sources'])
    for sid in sorted(by_id):
        if not any(s.get('id') == sid for s in ordered):
            plat = 'qq' if sid.startswith('qq:') else 'wechat'
            ordered.append({'id': sid, 'platform': plat, 'child_id': '', 'name': sid, 'enabled': True})

    for src in ordered:
        sid = src['id']
        if sid in seen:
            continue
        seen.add(sid)
        row = by_id.get(sid, {})
        last_ok = _parse_iso(row.get('last_success'))
        stale_hours = round((now - last_ok).total_seconds() / 3600.0, 1) if last_ok else None
        err = str(row.get('error') or '')
        status = 'ok'
        if not src.get('enabled', True):
            status = 'disabled'
        elif err:
            status = 'error'
        elif stale_hours is not None and stale_hours >= 24:
            status = 'stale'

        plat_label = 'QQ群' if src.get('platform') == 'qq' else '微信群'
        alert_msg = ''
        if status in ('error', 'stale'):
            days_txt = f'已 {int(stale_hours // 24)} 天未同步' if stale_hours and stale_hours >= 48 else (f'已 {int(stale_hours)} 小时未同步' if stale_hours else '尚未成功同步')
            if src.get('platform') == 'qq':
                alert_msg = f'{plat_label}「{src.get("name") or sid}」{days_txt}（QQ 登录可能已过期，需重新扫码授权）'
            else:
                alert_msg = f'{plat_label}「{src.get("name") or sid}」{days_txt}：{err or "请检查微信采集器"}'
            alerts.append(alert_msg)

        items.append({
            'id': sid,
            'platform': src.get('platform', 'wechat'),
            'platform_label': plat_label,
            'name': src.get('name') or sid,
            'child_id': src.get('child_id') or '',
            'enabled': bool(src.get('enabled', True)),
            'status': status,
            'msg_count': msg_counts.get(sid, 0),
            'last_attempt': row.get('last_attempt', ''),
            'last_success': row.get('last_success', ''),
            'last_message_time': row.get('last_message_time', ''),
            'stale_hours': stale_hours,
            'error': err,
            'alert': alert_msg,
        })
    return {'enabled': config['enabled'], 'sources': items, 'alerts': alerts}


def save_manual_task(cfg, child, *, title, due='', source='家长链接收藏', action='', request_key=''):
    """Save one parent-confirmed manual task / link item idempotently into `manual_tasks` (0 new DDL)."""
    clean_title = str(title or '').replace('\x00', '').strip()[:120]
    if not clean_title:
        raise InboxError('事项标题不能为空')
    clean_due = str(due or '').strip()[:20] or cfg.today()
    clean_source = str(source or '家长添加').strip()[:40]
    clean_action = str(action or '').replace('\x00', '').strip()[:1200]
    seed = str(request_key or '').strip() or f'{child["id"]}:{clean_title}:{clean_action[:120]}'
    tid = 'M' + hashlib.sha256(seed.encode('utf-8')).hexdigest()[:10].upper()
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        conn.execute(
            '''INSERT OR REPLACE INTO manual_tasks
               (id, child, title, due, original_status, source, action)
               VALUES (?,?,?,?,?,?,?)''',
            (tid, child['name'], clean_title, clean_due, '待跟进', clean_source, clean_action),
        )
    return {'ok': True, 'task_id': tid, 'title': clean_title}


def update_task_status(cfg, task_id, status, note=''):
    """Mark any task (`manual_tasks` or `agent_items`) done / pending cleanly."""
    if status not in ('已完成', '待跟进', '已取消'):
        raise InboxError('任务状态只能是 已完成 / 待跟进 / 已取消')
    tid = str(task_id or '').strip()[:120]
    if not tid:
        raise InboxError('缺少任务编号')
    now = cfg.now_iso()
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        conn.execute('INSERT OR REPLACE INTO task_updates(id, status, note, updated) VALUES (?,?,?,?)', (tid, status, str(note or '')[:400], now))
        conn.execute('INSERT INTO task_history(task_id, status, note, updated) VALUES (?,?,?,?)', (tid, status, str(note or '')[:400], now))
    return {'ok': True, 'task_id': tid, 'status': status, 'updated': now}


def act_on_notice(cfg, item_id, action):
    """Parent 1-click accept or dismiss on a pending AI-extracted WeChat/QQ school notice."""
    if action not in ('accept', 'dismiss'):
        raise InboxError('操作只支持 accept 或 dismiss')
    iid = str(item_id or '').strip()[:120]
    now = cfg.now_iso()
    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        row = conn.execute('SELECT * FROM agent_items WHERE id=?', (iid,)).fetchone()
        if row is None:
            raise InboxError('找不到这条群通知', 404, 'not_found')
        new_state = 'accepted' if action == 'accept' else 'dismissed'
        conn.execute('UPDATE agent_items SET state=?, updated=? WHERE id=?', (new_state, now, iid))
        conn.execute(
            'INSERT INTO agent_item_events(item_id, at, kind, actor, before, after, note, prev_updated) VALUES (?,?,?,?,?,?,?,?)',
            (iid, now, action, 'parent', row['state'], new_state, '', row['updated']),
        )
    return {'ok': True, 'item_id': iid, 'state': new_state}
