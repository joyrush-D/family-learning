"""Clean, bounded background Inbox Worker (replaces 12,047-line monolithic family_agent.py).

CLI contract preserved 100% for `local.family-learning.agent.plist`:
    python3 family_agent.py --root <ROOT> --data <DATA> --once
"""
import argparse
import hashlib
import json
import re
import sys

from ...core import llm
from ...core.config import RuntimeConfig, json_canonical
from ...core.db import ensure_schema, tx
from . import store as inbox_store


_EXTRACT_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['items'],
    'properties': {
        'items': {
            'type': 'array',
            'maxItems': 10,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['title', 'body', 'due', 'evidence'],
                'properties': {
                    'title': {'type': 'string'},
                    'body': {'type': 'string'},
                    'due': {'type': 'string'},
                    'evidence': {'type': 'string'},
                },
            },
        },
    },
}

_NOTICE_CUES = ('作业', '通知', '默写', '背诵', '朗读', '预习', '练习', '带', '提交', '打卡', '明天', '周一', '周二', '周三', '周四', '周五', '下周', '考试', '听写', '订正')


def _extract_local(messages):
    """Deterministic fallback notice extractor when LLM is unconfigured or unavailable."""
    items = []
    for m in messages:
        text = str(m.get('text') or '').strip()
        if len(text) < 6:
            continue
        if not any(k in text for k in _NOTICE_CUES):
            continue
        first_line = text.splitlines()[0].strip()
        title = first_line[:60] + ('…' if len(first_line) > 60 else '')
        m_date = re.search(r'(20\d{2}-\d{2}-\d{2})', text)
        items.append({
            'title': title,
            'body': text[:400],
            'due': m_date.group(1) if m_date else '',
            'evidence': f'{m.get("sender") or "群成员"} ({str(m.get("time") or "")[:16]}): {first_line[:120]}',
        })
    return items[:8]


def _extract_batch(cfg, child_id, source_name, messages):
    """Extract actionable school homework/notices from a batch of raw WeChat/QQ messages."""
    state = llm.model_state(cfg.data)
    if state.get('configured') and messages:
        lines = []
        for m in messages[:25]:
            txt = str(m.get('text') or '').strip()
            if not txt:
                continue
            lines.append(f'[{str(m.get("time") or "")[:16]}] {m.get("sender") or "成员"}: {txt[:500]}')
        if not lines:
            return []
        try:
            res = llm.chat_json(
                [
                    {
                        'role': 'system',
                        'content': (
                            '你是家庭通知整理助手。只从下方班级微信/QQ群消息中提炼**确实需要孩子或家长跟进的作业或重要通知**；'
                            '忽略闲聊、点赞、收到、接龙重复刷屏。严格返回 JSON。'
                            '如果某条没有明确截止日期，due 留空字符串 ""，绝不编造日期。'
                        ),
                    },
                    {'role': 'user', 'content': f'群名：{source_name}\n今天：{cfg.today()}\n\n' + '\n'.join(lines)},
                ],
                _EXTRACT_SCHEMA,
                'family_v2_inbox_extract',
                data_path=cfg.data,
                db_path=cfg.db_path,
                use_light=True,
                timeout=45,
                max_tokens=2000,
            )
            return list(res.get('items') or [])[:10]
        except (llm.LLMUnavailable, llm.LLMError):
            pass
    return _extract_local(messages)


def run_once(cfg):
    """Process one bounded batch of newly ingested unprocessed WeChat/QQ messages."""
    config = inbox_store.load_agent_config(cfg)
    now = cfg.now_iso()
    if not config['enabled']:
        return {'state': 'disabled', 'processed': 0, 'created': 0}

    sources_by_id = {s['id']: s for s in config['sources'] if s.get('enabled')}
    processed = 0
    created = 0

    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        rows = conn.execute(
            'SELECT source_id, id, payload FROM agent_messages WHERE processed=0 ORDER BY rowid ASC LIMIT 30'
        ).fetchall()

    by_source = {}
    for r in rows:
        try:
            payload = json.loads(r['payload'] or '{}')
        except ValueError:
            payload = {}
        by_source.setdefault(r['source_id'], []).append((r['id'], payload))

    for sid, batch in by_source.items():
        src = sources_by_id.get(sid)
        msgs = [p for _, p in batch]
        extracted = _extract_batch(cfg, src['child_id'], src.get('name') or sid, msgs) if src else []
        job_id = 'v2:' + hashlib.sha256(json_canonical([sid, [mid for mid, _ in batch]])).hexdigest()[:24]

        with tx(cfg.db_path, immediate=True) as conn:
            ensure_schema(conn)
            for idx, it in enumerate(extracted):
                title = str(it.get('title') or '').strip()[:120]
                if not title:
                    continue
                iid = 'item_' + hashlib.sha256(json_canonical([sid, job_id, idx, title])).hexdigest()[:20]
                exists = conn.execute('SELECT 1 FROM agent_items WHERE id=?', (iid,)).fetchone()
                if exists is None:
                    conn.execute(
                        '''INSERT INTO agent_items
                           (id, job_id, child_id, kind, title, body, evidence, due, state, created, updated, task_id, plan)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            iid, job_id, src['child_id'], 'school', title,
                            str(it.get('body') or '')[:2000], str(it.get('evidence') or '')[:1000],
                            str(it.get('due') or '')[:20], 'pending', now, now, '', '{}',
                        ),
                    )
                    created += 1
            for mid, _ in batch:
                conn.execute('UPDATE agent_messages SET processed=1 WHERE source_id=? AND id=?', (sid, mid))
                processed += 1

    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        conn.execute(
            "INSERT OR REPLACE INTO agent_runtime(id, state, last_run, last_error) VALUES (1, 'ok', ?, '')",
            (now,),
        )

    return {'state': 'ok', 'processed': processed, 'created': created}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Family Learning v2 Inbox Worker')
    parser.add_argument('--root', default='')
    parser.add_argument('--data', default='')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args(argv)
    cfg = RuntimeConfig(root=args.root or None, data=args.data or None)
    res = run_once(cfg)
    print(json.dumps(res, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
