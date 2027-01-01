"""Zero-privacy, read-only live production sanity & freshness gate.

Verifies real data-shape invariants and real user-facing entry URLs without
reading, logging, or printing any private household text, names, or secrets.

CLI:
    python3 -m family_learning.core.sanity --root /path/to/app --url http://127.0.0.1:8765
"""
import argparse
import datetime as dt
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

from . import storage
from .config import RuntimeConfig, TZ, load_profiles
from .db import open_read_only, table_exists


_RAW_PLACEHOLDER_PREFIXES = ('[image', '[file', '[sticker', '[emoji', '[图片', '[文件')


def run_checks(cfg, urls=('http://127.0.0.1:8765',)):
    """Return strictly privacy-safe `{ok, checks, failures}` summary (0-DDL)."""
    today = cfg.today()
    today_d = dt.date.fromisoformat(today)
    cutoff_7d = (today_d - dt.timedelta(days=7)).isoformat()
    cutoff_backup = (today_d - dt.timedelta(days=1)).isoformat()

    failures = []
    checks = {}

    # 1. Database & upload readability + backup freshness (metadata only)
    conn = open_read_only(cfg.db_path)
    if conn is None:
        failures.append('database_missing')
    else:
        try:
            profiles = load_profiles(conn, cfg)
            checks['profiles_count'] = len(profiles)
            if not profiles:
                failures.append('no_child_profiles')
            if table_exists(conn, 'uploads'):
                broken_uploads = 0
                total_uploads = 0
                for row in conn.execute('SELECT id FROM uploads'):
                    total_uploads += 1
                    try:
                        storage.read_upload(cfg, row['id'])
                    except storage.StorageError:
                        broken_uploads += 1
                checks['uploads_total'] = total_uploads
                checks['uploads_broken'] = broken_uploads
                if broken_uploads:
                    failures.append(f'broken_uploads:{broken_uploads}')
            if table_exists(conn, 'parent_sessions'):
                checks['parent_sessions'] = int(conn.execute('SELECT count(*) FROM parent_sessions').fetchone()[0])
        finally:
            conn.close()

    bdir = Path(cfg.data) / 'backups'
    latest_backup = ''
    if bdir.is_dir():
        archives = sorted(p.name for p in bdir.glob('family-20*.zip') if p.is_file())
        if archives:
            latest_backup = archives[-1].removeprefix('family-').removesuffix('.zip')
    checks['latest_backup_day'] = latest_backup
    if latest_backup and latest_backup < cutoff_backup:
        failures.append(f'backup_stale:{latest_backup}')

    # 2. Live HTTP entrypoints & first-screen freshness invariants per child
    opener = build_opener(ProxyHandler({}))
    url_results = {}
    first_ok_base = ''
    for raw_u in urls:
        base = str(raw_u or '').strip().rstrip('/')
        if not base:
            continue
        try:
            with opener.open(f'{base}/api/health', timeout=4) as r:
                h = json.loads(r.read())
                url_results[base] = {'status': r.status, 'version': h.get('version', '')}
                if r.status == 200 and not first_ok_base:
                    first_ok_base = base
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as e:
            url_results[base] = {'error': type(e).__name__}
            failures.append(f'unreachable:{base}')
    checks['urls'] = url_results

    if first_ok_base:
        try:
            with opener.open(f'{first_ok_base}/api/day', timeout=5) as r:
                d0 = json.loads(r.read())
            llm_info = d0.get('llm') or {}
            checks['llm_configured'] = bool(llm_info.get('configured'))
            checks['llm_healthy'] = bool(llm_info.get('healthy'))
            if llm_info.get('configured') and not llm_info.get('healthy'):
                failures.append('llm_unhealthy')

            child_checks = {}
            for c in (d0.get('children') or []):
                cid = c['id']
                with opener.open(f'{first_ok_base}/api/day?child_id={cid}', timeout=5) as rc:
                    dc = json.loads(rc.read())
                open_tasks = (dc.get('tasks') or {}).get('open') or []
                stale_tasks = sum(
                    1 for t in open_tasks
                    if not t.get('effective_day') or str(t['effective_day']) < cutoff_7d
                )
                notices = dc.get('notices') or []
                stale_notices = sum(
                    1 for n in notices
                    if n.get('created') and str(n['created'])[:10] < cutoff_7d
                )
                hls = (dc.get('digest') or {}).get('highlights') or []
                stale_hls = sum(
                    1 for h in hls
                    if h.get('time') and str(h['time'])[:10] < cutoff_7d
                )
                raw_placeholders = sum(
                    1 for h in hls
                    if str(h.get('title') or '').strip().startswith(_RAW_PLACEHOLDER_PREFIXES)
                )
                child_checks[cid] = {
                    'open_tasks': len(open_tasks),
                    'stale_tasks': stale_tasks,
                    'stale_notices': stale_notices,
                    'stale_highlights': stale_hls,
                    'raw_placeholder_titles': raw_placeholders,
                }
                if stale_tasks:
                    failures.append(f'{cid}:stale_open_tasks:{stale_tasks}')
                if stale_notices:
                    failures.append(f'{cid}:stale_notices:{stale_notices}')
                if stale_hls:
                    failures.append(f'{cid}:stale_highlights:{stale_hls}')
                if raw_placeholders:
                    failures.append(f'{cid}:raw_placeholder_titles:{raw_placeholders}')
            checks['children'] = child_checks
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as e:
            failures.append(f'day_probe_failed:{type(e).__name__}')

    return {'ok': not failures, 'today': today, 'checks': checks, 'failures': failures}


def main(argv=None):
    ap = argparse.ArgumentParser(description='Zero-privacy live production sanity & freshness check')
    ap.add_argument('--root', default='')
    ap.add_argument('--data', default='')
    ap.add_argument('--url', action='append', dest='urls', default=[])
    args = ap.parse_args(argv)
    cfg = RuntimeConfig(root=args.root or None, data=args.data or None)
    urls = list(args.urls) if args.urls else ['http://127.0.0.1:8765']
    if cfg.lan_url and cfg.lan_url not in urls:
        urls.append(cfg.lan_url)
    res = run_checks(cfg, urls=urls)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
