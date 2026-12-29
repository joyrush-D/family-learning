"""Clean HTTP/TLS server for Family Learning v2.

Thin routing + auth + static asset layer (< 380 lines). All business logic lives in `domains/`.
100% compatible with existing 41 parent_sessions, LAN no-login mode, child Cookie/CSRF,
WhisperKit local ASR, and WeChat/QQ collector endpoints.
"""
import gzip
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from socketserver import TCPServer
import sqlite3
import ssl
import sys
from urllib.parse import parse_qs, urlparse, urlsplit

from . import VERSION
from .core import auth, llm, storage, tls
from .core.config import RuntimeConfig, load_profiles
from .core.db import ensure_schema, open_read_only, open_rw, tx
from .domains.assistant import practice_gen
from .domains.assistant import router as assistant_router
from .domains.growth import camp as camp_mod
from .domains.growth import motivation
from .domains.inbox import agenda as agenda_mod
from .domains.inbox import store as inbox_store
from .domains.inbox import worker as inbox_worker
from .domains.learning import records as rec_mod


WEB_DIR = Path(__file__).resolve().parent / 'web'

_STATIC_FILES = {
    '/': ('parent/index.html', 'text/html; charset=utf-8'),
    '/index.html': ('parent/index.html', 'text/html; charset=utf-8'),
    '/parent.js': ('parent/parent.js', 'application/javascript; charset=utf-8'),
    '/parent.css': ('parent/parent.css', 'text/css; charset=utf-8'),
    '/child': ('child/index.html', 'text/html; charset=utf-8'),
    '/child/': ('child/index.html', 'text/html; charset=utf-8'),
    '/child/child.js': ('child/child.js', 'application/javascript; charset=utf-8'),
    '/child/child.css': ('child/child.css', 'text/css; charset=utf-8'),
    '/login.html': ('login/login.html', 'text/html; charset=utf-8'),
    '/login.js': ('login/login.js', 'application/javascript; charset=utf-8'),
}
_HTML_ASSET_RE = re.compile(
    rb'((?:href|src)=")((?:\.?/)(?:parent|child/child|child|login)\.(?:css|js))(?:\?v=[^"]*)?(")'
)


def _version_html(body_bytes):
    """Automatically append ?v={VERSION} to first-party JS/CSS tags so browser caches never drift."""
    ver = VERSION.encode('ascii')
    return _HTML_ASSET_RE.sub(lambda m: m.group(1) + m.group(2) + b'?v=' + ver + m.group(3), body_bytes)


def _load_or_create_csrf_token(data_path):
    """Persist per-install anti-CSRF token (0o600 dotfile, excluded from backups) so restarts never break open tabs."""
    p = Path(data_path) / '.csrf_token'
    try:
        if p.is_file() and not p.is_symlink():
            tok = p.read_text(encoding='utf-8').strip()
            if 32 <= len(tok) <= 128 and re.fullmatch(r'[A-Za-z0-9_-]+', tok):
                return tok
    except OSError:
        pass
    tok = secrets.token_urlsafe(32)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name('.csrf_token.tmp.' + secrets.token_hex(4))
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (tok + '\n').encode('ascii'))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, p)
    except OSError:
        pass
    return tok


class CleanHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, address, handler_cls, cfg, token):
        self.cfg = cfg
        self.token = token
        super().__init__(address, handler_cls)

    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class CleanTLSServer(CleanHTTPServer):
    def __init__(self, address, handler_cls, cfg, token, ssl_ctx):
        super().__init__(address, handler_cls, cfg, token)
        self.ssl_ctx = ssl_ctx

    def get_request(self):
        conn, addr = self.socket.accept()
        return self.ssl_ctx.wrap_socket(conn, server_side=True, do_handshake_on_connect=False), addr

    def finish_request(self, request, client_address):
        import ssl
        try:
            request.settimeout(15)
            request.do_handshake()
            request.settimeout(None)
        except (OSError, ssl.SSLError):
            return
        super().finish_request(request, client_address)


class FamilyHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        try:
            self.request.settimeout(60)
        except OSError:
            pass

    def log_message(self, *args):
        pass

    def _log_error_meta(self, status, extra=''):
        """Log strictly privacy-safe metadata (no query strings, no bodies, no user names) for >=400 responses."""
        try:
            path_only = urlsplit(getattr(self, 'path', '') or '').path or '/'
            cmd = getattr(self, 'command', '?') or '?'
            suffix = f' {extra}' if extra else ''
            print(f'[HTTP] {status} {cmd} {path_only}{suffix}', file=sys.stderr, flush=True)
        except Exception:
            pass

    @property
    def cfg(self):
        return self.server.cfg

    @property
    def csrf_token(self):
        return self.server.token

    def _cookies(self):
        c = SimpleCookie()
        raw = self.headers.get('Cookie') or ''
        if raw:
            try:
                c.load(raw)
            except Exception:
                pass
        return c

    def _cookie_val(self, name):
        c = self._cookies()
        return c[name].value if name in c else ''

    def _client_ip(self):
        return (self.client_address[0] or '').strip()

    def _is_loopback(self):
        return self._client_ip() in ('127.0.0.1', '::1', '::ffff:127.0.0.1')

    def _is_https(self):
        if isinstance(self.connection, ssl.SSLSocket):
            return True
        proto = (self.headers.get('X-Forwarded-Proto') or '').strip().lower()
        return proto == 'https'

    def _is_direct_lan(self):
        ip = self._client_ip().removeprefix('::ffff:')
        if self.headers.get('X-Forwarded-For') or self.headers.get('X-Real-IP'):
            return False
        return self._is_loopback() or (self.cfg.lan_no_login and auth.lan_address(ip))

    def _host_only(self):
        raw = (self.headers.get('Host') or '').strip().lower()
        if not raw:
            return ''
        if raw.startswith('['):
            end = raw.find(']')
            return raw[1:end] if end > 0 else raw
        return raw.split(':', 1)[0]

    def _access_configs(self):
        primary = auth.read_config(self.cfg.data)
        if primary is None:
            return []
        out = [primary]
        try:
            lan = auth.lan_config(primary)
            if lan:
                out.append(lan)
        except auth.AccessError:
            pass
        return out

    def _matching_access_config(self):
        cfgs = self._access_configs()
        if not cfgs:
            return None
        host = self._host_only()
        for c in cfgs:
            ch = (urlsplit(c['base_url']).hostname or '').lower()
            if ch and ch == host:
                return c
        return cfgs[0]

    def _valid_host(self):
        """Block DNS-rebinding Host headers while allowing loopback, LAN IP, .local, and configured hosts."""
        host = self._host_only()
        if not host or host in ('127.0.0.1', 'localhost', '::1'):
            return True
        if auth.lan_address(host) or host.endswith('.local'):
            return True
        try:
            for c in self._access_configs():
                ch = (urlsplit(c['base_url']).hostname or '').lower()
                if ch == host:
                    return True
        except auth.AccessError:
            return False
        if self.cfg.lan_url:
            if (urlsplit(self.cfg.lan_url).hostname or '').lower() == host:
                return True
        if self.cfg.child_public_url:
            if (urlsplit(self.cfg.child_public_url).hostname or '').lower() == host:
                return True
        return False

    def reply(self, status, body, kind='application/json; charset=utf-8', headers=None):
        """Compatibility helper for core.auth.dispatch()."""
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self._send(status, bytes(body), kind, headers)

    def _parent_authorized(self):
        """Verify parent access: exact compatibility with existing access.json + 41 parent_sessions (0-DDL)."""
        if self._is_direct_lan():
            return True
        cfgs = self._access_configs()
        if not cfgs:
            return True
        secret = auth._secret(self.headers)
        if secret:
            conn = open_read_only(self.cfg.db_path)
            if conn is not None:
                try:
                    import time
                    from .core.db import table_exists
                    if table_exists(conn, 'parent_sessions'):
                        fps = [auth._fingerprint(c) for c in cfgs]
                        ph = ','.join('?' for _ in fps)
                        row = conn.execute(
                            f'SELECT 1 FROM parent_sessions WHERE hash=? AND expires>? AND config_hash IN ({ph})',
                            (auth._digest(secret), int(time.time()), *fps),
                        ).fetchone()
                        if row is not None:
                            return True
                finally:
                    conn.close()
        if not auth.has_session_cookie(self.headers):
            for c in cfgs:
                if auth.authorized(self.headers, c, rate_limit=True):
                    return True
        return False

    def _check_parent_csrf(self):
        if self.headers.get('X-Family-Token', '') != self.csrf_token:
            self._json(403, {'error': '会话校验未通过，请刷新页面后重试', 'code': 'csrf_invalid'})
            return False
        return True

    def _read_body(self, max_bytes=2 * 1024 * 1024):
        try:
            length = int(self.headers.get('Content-Length') or '0')
        except ValueError:
            raise ValueError('请求长度不正确')
        if length < 0 or length > max_bytes:
            raise ValueError('请求体超出大小限制')
        return self.rfile.read(length) if length else b''

    def _read_json(self, max_bytes=2 * 1024 * 1024):
        raw = self._read_body(max_bytes)
        if not raw:
            return {}
        try:
            val = json.loads(raw.decode('utf-8'))
        except Exception:
            raise ValueError('JSON 格式不正确') from None
        if not isinstance(val, dict):
            raise ValueError('请求须为 JSON 对象')
        return val

    def _send(self, status, body, content_type, extra_headers=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        if status == 200 and content_type.startswith('text/html'):
            body = _version_html(body)
        if status >= 400:
            self._log_error_meta(status)
        headers = {
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'",
        }
        if len(body) >= 1024 and 'gzip' in (self.headers.get('Accept-Encoding') or '') and (
            content_type.startswith('application/json') or content_type.startswith('text/') or content_type.startswith('application/javascript')
        ):
            body = gzip.compress(body, mtime=0)
            headers['Content-Encoding'] = 'gzip'
            headers['Vary'] = 'Accept-Encoding'
        if extra_headers:
            headers.update(extra_headers)
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        for k, v in headers.items():
            if isinstance(v, list):
                for item in v:
                    self.send_header(k, item)
            else:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj, extra_headers=None):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', extra_headers)

    def _serve_static(self, rel_path, mime):
        p = WEB_DIR / rel_path
        if not p.is_file():
            return self._json(404, {'error': '页面资源不存在'})
        self._send(200, p.read_bytes(), mime)

    def _resolve_child(self, require_csrf=False):
        secret = self._cookie_val(camp_mod.COOKIE_NAME)
        child = camp_mod.resolve_session(self.cfg, secret)
        if child is None:
            self._json(401, {'error': '请通过家长的专属链接进入成长营地', 'code': 'child_unauthenticated'})
            return None, ''
        if require_csrf and self.headers.get('X-Child-CSRF', '') != camp_mod.csrf_token(secret):
            self._json(403, {'error': '营地校验未通过，请刷新重试', 'code': 'child_csrf_invalid'})
            return None, ''
        return child, secret

    # ---------- GET ----------
    def do_GET(self):
        try:
            self._handle_get()
        except auth.AccessError as e:
            self._json(403, {'error': str(e), 'code': 'access_error'})
        except (sqlite3.Error, OSError):
            self._json(503, {'error': '服务暂时繁忙，请稍后刷新重试', 'code': 'service_unavailable'})
        except Exception as e:
            self._log_error_meta(500, f'exc={type(e).__name__}')
            self._json(500, {'error': '服务遇到临时异常，请稍后刷新重试', 'code': 'internal_error'})

    def _handle_get(self):
        if not self._valid_host():
            return self._json(403, {'error': '不支持的访问主机地址', 'code': 'invalid_host'})
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query, keep_blank_values=True)

        if path == '/api/health':
            return self._json(200, {'ok': True, 'version': VERSION, 'today': self.cfg.today(), 'tls': self._is_https()})

        if path == '/favicon.ico':
            return self._send(204, b'', 'image/x-icon')

        if path == '/family-ca.crt':
            ca_bytes = tls.ca_certificate(self.cfg.data)
            if not ca_bytes:
                return self._json(404, {'error': '尚未签发家庭内网证书'})
            return self._send(200, ca_bytes, 'application/x-x509-ca-cert', {
                'Content-Disposition': 'attachment; filename="family-ca.crt"',
            })

        if path == '/child':
            return self._send(302, b'', 'text/plain; charset=utf-8', {'Location': 'child/'})

        # Child public assets & child API (completely isolated from parent auth)
        if path in ('/child/', '/child/child.js', '/child/child.css', '/login.html', '/login.js'):
            rel, mime = _STATIC_FILES[path]
            return self._serve_static(rel, mime)

        if path == '/child/api/state':
            child, secret = self._resolve_child(require_csrf=False)
            if child is None:
                return
            snap = camp_mod.child_snapshot(self.cfg, child)
            snap['csrf'] = camp_mod.csrf_token(secret)
            snap['asr'] = {'configured': bool(self.cfg.asr_url)}
            return self._json(200, snap)

        if path in ('/login', '/login.js'):
            access_cfg = self._matching_access_config()
            if access_cfg is not None:
                if auth.dispatch(self, access_cfg, lambda: open_rw(self.cfg.db_path), WEB_DIR / 'login'):
                    return
            rel = 'login/login.html' if path == '/login' else 'login/login.js'
            mime = 'text/html; charset=utf-8' if path == '/login' else 'application/javascript; charset=utf-8'
            return self._serve_static(rel, mime)

        # Parent static pages
        if path in ('/', '/index.html', '/parent.js', '/parent.css'):
            if path in ('/', '/index.html') and not self._parent_authorized():
                return self._serve_static('login/login.html', 'text/html; charset=utf-8')
            rel, mime = _STATIC_FILES[path]
            return self._serve_static(rel, mime)

        # Parent-protected endpoints
        if not self._parent_authorized():
            return self._json(401, {'error': '请先登录家长端', 'code': 'parent_unauthenticated'})

        if path.startswith('/upload/'):
            uid = path[len('/upload/'):].strip('/')
            try:
                info, raw = storage.read_upload(self.cfg, uid)
            except storage.StorageError as e:
                return self._json(e.status, {'error': str(e), 'code': e.code})
            return self._send(200, raw, info['mime'], {'Cache-Control': 'private, max-age=3600'})

        if path == '/api/day':
            cid = (qs.get('child_id') or [''])[0]
            day = (qs.get('day') or [''])[0]
            snap = agenda_mod.parent_day_snapshot(self.cfg, cid, day)
            snap['token'] = self.csrf_token
            snap['asr'] = {'configured': bool(self.cfg.asr_url)}
            mstate = llm.model_state(self.cfg.data)
            llm_alert = llm.health_alert(self.cfg.data, self.cfg.db_path)
            snap['llm'] = {
                'configured': mstate.get('configured', False),
                'healthy': bool(mstate.get('configured', False) and not llm_alert),
                'alert': llm_alert,
            }
            snap['model'] = mstate
            snap['auth_enabled'] = bool(self._access_configs())
            snap['tls'] = {'active': self._is_https(), 'ca_available': bool(tls.ca_certificate(self.cfg.data))}
            snap['version'] = VERSION
            return self._json(200, snap)

        # Lightweight compatibility endpoint for WeChat / QQ NapCat collectors (which fetch `token` here)
        if path == '/api/state':
            snap = agenda_mod.parent_day_snapshot(self.cfg)
            mstate = llm.model_state(self.cfg.data)
            llm_alert = llm.health_alert(self.cfg.data, self.cfg.db_path)
            return self._json(200, {
                'ok': True, 'version': VERSION, 'today': snap['today'], 'token': self.csrf_token,
                'children': snap['children'], 'sources_health': snap['sources_health'],
                'asr': {'configured': bool(self.cfg.asr_url)},
                'llm': {
                    'configured': mstate.get('configured', False),
                    'healthy': bool(mstate.get('configured', False) and not llm_alert),
                    'alert': llm_alert,
                },
            })

        if path == '/api/agent/collector':
            return self._json(200, inbox_store.collector_plan(self.cfg, fragment=False))

        if path == '/api/agent/fragment/plan':
            return self._json(200, inbox_store.collector_plan(self.cfg, fragment=True))

        if path == '/api/settings':
            conn = open_read_only(self.cfg.db_path)
            try:
                health = inbox_store.sources_health(conn, self.cfg)
                children = load_profiles(conn, self.cfg) if conn is not None else []
            finally:
                if conn is not None:
                    conn.close()
            return self._json(200, {
                'ok': True, 'children': children,
                'sources_health': health,
                'model': llm.model_state(self.cfg.data),
                'usage': llm.usage_summary(self.cfg.db_path),
                'asr': {'configured': bool(self.cfg.asr_url)},
                'tls': tls.status(self.cfg.data),
            })

        return self._json(404, {'error': '未找到接口'})

    # ---------- POST ----------
    def do_POST(self):
        try:
            self._handle_post()
        except auth.AccessError as e:
            self._json(403, {'error': str(e), 'code': 'access_error'})
        except (sqlite3.Error, OSError):
            self._json(503, {'error': '保存暂时遇到繁忙，请稍后重试', 'code': 'service_unavailable'})
        except Exception as e:
            self._log_error_meta(500, f'exc={type(e).__name__}')
            self._json(500, {'error': '服务遇到临时异常，请稍后重试', 'code': 'internal_error'})

    def _handle_post(self):
        if not self._valid_host():
            return self._json(403, {'error': '不支持的访问主机地址', 'code': 'invalid_host'})
        parsed = urlparse(self.path)
        path = parsed.path

        # 1. Parent Login / Logout (exact auth.dispatch compat with public HTTPS + LAN dual entry + 41 sessions)
        if path in ('/api/parent/login', '/api/parent/logout'):
            access_cfg = self._matching_access_config()
            if access_cfg is not None:
                if auth.dispatch(self, access_cfg, lambda: open_rw(self.cfg.db_path), WEB_DIR / 'login'):
                    return
            return self._json(200, {'ok': True})

        # 2. Child endpoints (strictly isolated via child session cookie + X-Child-CSRF)
        if path == '/child/api/redeem':
            try:
                obj = self._read_json(4096)
                res = camp_mod.redeem_invite(self.cfg, obj.get('invite', ''))
                is_proxied = bool(
                    self.headers.get('X-Forwarded-For')
                    or self.headers.get('X-Real-IP')
                    or self.headers.get('X-Forwarded-Proto')
                )
                is_https = self._is_https()
                # Only emit `; Secure` when the actual connection is HTTPS so LAN HTTP never burns invites!
                sec_flag = '; Secure' if is_https else ''
                cpath = '/child/'
                if is_proxied or is_https:
                    ac = self._matching_access_config()
                    if ac and auth._path(ac) != '/':
                        cpath = auth._path(ac) + 'child/'
                    elif self.cfg.child_cookie_path:
                        cpath = self.cfg.child_cookie_path
                cookie = f'{camp_mod.COOKIE_NAME}={res["secret"]}; Path={cpath}; HttpOnly; SameSite=Lax; Max-Age={camp_mod.SESSION_TTL}{sec_flag}'
                return self._json(200, {'ok': True, 'child_id': res['child_id'], 'csrf': res['csrf']}, {'Set-Cookie': cookie})
            except (camp_mod.CampError, ValueError) as e:
                return self._json(getattr(e, 'status', 400), {'error': str(e), 'code': getattr(e, 'code', 'error')})

        if path.startswith('/child/api/'):
            child, _ = self._resolve_child(require_csrf=True)
            if child is None:
                return
            try:
                if path == '/child/api/transcribe':
                    # Bounded child voice input (<= 2 MiB / ~30s) via local WhisperKit ASR
                    raw = self._read_body(2 * 1024 * 1024)
                    ctype = (self.headers.get('Content-Type') or '').split(';')[0].strip().lower()
                    mime = storage.sniff_mime(raw[:64]) or ctype or 'audio/webm'
                    qs = parse_qs(parsed.query, keep_blank_values=True)
                    lang = (qs.get('lang') or ['zh'])[0]
                    if lang not in ('zh', 'en'):
                        lang = 'zh'
                    text = llm.transcribe_audio(raw, mime, asr_url=self.cfg.asr_url, asr_model=self.cfg.asr_model, language=lang)
                    return self._json(200, {'ok': True, 'text': text})
                obj = self._read_json(32768)
                if path == '/child/api/event':
                    return self._json(200, camp_mod.record_child_event(self.cfg, child, obj))
                if path == '/child/api/practice/hint':
                    return self._json(200, camp_mod.practice_request_hint(self.cfg, child, obj.get('practice_set_id', ''), obj.get('item_id', '')))
                if path == '/child/api/practice/submit':
                    return self._json(200, camp_mod.practice_submit_answer(self.cfg, child, obj.get('practice_set_id', ''), obj.get('item_id', ''), obj.get('answer', ''), reflection=obj.get('reflection', '')))
                if path == '/child/api/practice/coach':
                    return self._json(200, camp_mod.practice_socratic_coach(self.cfg, child, obj.get('practice_set_id', ''), obj.get('item_id', ''), obj.get('thought', '')))
                if path == '/child/api/helper':
                    return self._json(200, assistant_router.child_helper_reply(obj.get('text', ''), grade=child.get('grade', '')))
                return self._json(404, {'error': '未找到孩子端接口'})
            except (camp_mod.CampError, assistant_router.AssistantError, motivation.MotivationError, llm.LLMUnavailable, llm.LLMError, ValueError) as e:
                return self._json(getattr(e, 'status', 400), {'error': str(e), 'code': getattr(e, 'code', 'error')})

        # 3. Parent-protected API endpoints
        if not self._parent_authorized():
            return self._json(401, {'error': '请先登录家长端', 'code': 'parent_unauthenticated'})
        if not self._check_parent_csrf():
            return

        try:
            # Binary photo/audio upload
            if path == '/api/upload':
                raw = self._read_body(storage.MAX_UPLOAD_BYTES)
                fname = self.headers.get('X-Filename') or 'upload.jpg'
                rkey = self.headers.get('X-Request-Key') or ''
                saved = storage.save_upload(self.cfg, raw, fname, request_key=rkey or None)
                return self._json(200, {'ok': True, **saved})

            # Local WhisperKit voice transcription (accepts raw audio bytes OR JSON {upload_id})
            if path == '/api/transcribe':
                ctype = (self.headers.get('Content-Type') or '').split(';')[0].strip().lower()
                if ctype == 'application/json':
                    obj = self._read_json(4096)
                    info, raw = storage.read_upload(self.cfg, obj.get('upload_id', ''))
                    mime = info['mime']
                else:
                    raw = self._read_body(storage.MAX_UPLOAD_BYTES)
                    mime = storage.sniff_mime(raw[:64]) or ctype or 'audio/webm'
                text = llm.transcribe_audio(raw, mime, asr_url=self.cfg.asr_url, asr_model=self.cfg.asr_model)
                return self._json(200, {'ok': True, 'text': text})

            obj = self._read_json(2 * 1024 * 1024)

            if path == '/api/assistant/ask':
                return self._json(200, assistant_router.ask(self.cfg, obj))
            if path == '/api/assistant/confirm':
                return self._json(200, assistant_router.confirm(self.cfg, obj))
            if path == '/api/task/status':
                return self._json(200, inbox_store.update_task_status(self.cfg, obj.get('task_id', ''), obj.get('status', ''), obj.get('note', '')))
            if path == '/api/notice/action':
                return self._json(200, inbox_store.act_on_notice(self.cfg, obj.get('item_id', ''), obj.get('action', '')))
            if path == '/api/child/invite':
                return self._json(200, camp_mod.create_invite(self.cfg, obj.get('child_id', '')))
            if path == '/api/child/revoke':
                return self._json(200, camp_mod.revoke_child_access(self.cfg, obj.get('child_id', '')))
            if path == '/api/agent/ingest':
                return self._json(200, inbox_store.ingest(self.cfg, obj))
            if path == '/api/motivation/profile':
                cid = str(obj.get('child_id') or '').strip()
                with tx(self.cfg.db_path, immediate=True) as conn:
                    ensure_schema(conn)
                    child = next((p for p in load_profiles(conn, self.cfg) if p['id'] == cid), None)
                    if child is None:
                        return self._json(404, {'error': '找不到孩子档案'})
                    motivation.save_profile(conn, cid, obj)
                return self._json(200, {'ok': True})
            if path == '/api/inbox/refresh':
                res = inbox_worker.run_once(self.cfg)
                assistant_router.clear_inbox_summary_cache()
                return self._json(200, {'ok': True, **res})
            if path == '/api/practice/review-photo':
                cid = str(obj.get('child_id') or '').strip()
                psid = str(obj.get('practice_set_id') or '').strip()
                att_ids = [a for a in (obj.get('attachments') or []) if isinstance(a, str) and storage.HEX32.fullmatch(a)][:3]
                conn = open_read_only(self.cfg.db_path)
                try:
                    child = next((p for p in load_profiles(conn, self.cfg) if p['id'] == cid), None) if conn else None
                    pset = camp_mod.find_practice_set(conn, cid, practice_set_id=psid) if (conn and child) else None
                finally:
                    if conn is not None:
                        conn.close()
                if child is None or pset is None:
                    return self._json(404, {'error': '找不到对应巩固练习'})
                img_items = []
                for aid in att_ids:
                    try:
                        info, raw = storage.read_upload(self.cfg, aid)
                        if info.get('mime') in storage.IMAGE_MIMES:
                            img_items.append((raw, info['mime']))
                    except storage.StorageError:
                        pass
                grade_res = practice_gen.grade_paper_photo(self.cfg, child, pset, img_items, note=obj.get('note', ''))
                return self._json(200, {'ok': True, 'practice_set_id': pset['id'], 'short_code': pset['short_code'], **grade_res})
            if path == '/api/practice/review':
                cid = str(obj.get('child_id') or '').strip()
                conn = open_read_only(self.cfg.db_path)
                try:
                    child = next((p for p in load_profiles(conn, self.cfg) if p['id'] == cid), None) if conn else None
                finally:
                    if conn is not None:
                        conn.close()
                if child is None:
                    return self._json(404, {'error': '找不到孩子档案'})
                return self._json(200, camp_mod.parent_review_practice(
                    self.cfg, child, obj.get('practice_set_id', ''), obj.get('verdict', ''),
                    note=obj.get('note', ''), oral_explained=bool(obj.get('oral_explained', False)),
                ))
            if path == '/api/practice/generate':
                cid = str(obj.get('child_id') or '').strip()
                rid = obj.get('record_id')
                mode_override = str(obj.get('mode') or '').strip()
                conn = open_read_only(self.cfg.db_path)
                seen_prompts = []
                recent_ctx = None
                try:
                    child = next((p for p in load_profiles(conn, self.cfg) if p['id'] == cid), None) if conn else None
                    rec = conn.execute('SELECT * FROM records WHERE id=?', (rid,)).fetchone() if (conn and isinstance(rid, int)) else None
                    if conn and child and rec:
                        seen_prompts = camp_mod.collect_seen_prompts(conn, child['id'], record_id=rec['id'])
                        recent_ctx = camp_mod.build_recent_learning_context(
                            conn, child, record_id=rec['id'], subject=rec['subject'] or '',
                            topic_hint=rec['title'] or '', mode_override=mode_override,
                        )
                finally:
                    if conn is not None:
                        conn.close()
                if child is None or rec is None or rec['child'] != child['name']:
                    return self._json(404, {'error': '找不到对应错题'})
                gen = practice_gen.generate_practice(
                    self.cfg, child, rec['subject'] or '科目待定',
                    f"{rec['title']} {rec['note']}",
                    seen_prompts=seen_prompts, recent_context=recent_ctx,
                )
                pset = camp_mod.assign_practice_set(
                    self.cfg, child, record_id=rec['id'], subject=gen['subject'],
                    title=rec['title'], day=self.cfg.today(), items=gen['items'],
                    meta={
                        'adaptive_basis': (recent_ctx or {}).get('summary', ''),
                        'difficulty_policy': (recent_ctx or {}).get('difficulty_policy', 'first_attempt'),
                        'coaching_minutes': 15,
                    },
                )
                return self._json(200, {
                    'ok': True,
                    'practice_set_id': pset['practice_set_id'],
                    'items_count': len(gen['items']),
                    'adaptive_basis': (recent_ctx or {}).get('summary', ''),
                    'difficulty_policy': (recent_ctx or {}).get('difficulty_policy', 'first_attempt'),
                })
            if path == '/api/settings/model':
                return self._json(200, {'ok': True, 'model': llm.save_model(self.cfg.data, obj)})
            if path == '/api/settings/model/test':
                return self._json(200, llm.test_connection(self.cfg.data, db_path=self.cfg.db_path))

            return self._json(404, {'error': '未找到接口'})
        except (
            storage.StorageError, assistant_router.AssistantError, inbox_store.InboxError,
            camp_mod.CampError, rec_mod.RecordError, motivation.MotivationError,
            llm.LLMUnavailable, llm.LLMError, ValueError,
        ) as e:
            return self._json(getattr(e, 'status', 400), {'error': str(e), 'code': getattr(e, 'code', 'error')})


def _should_enable_tls(cfg):
    if os.environ.get('FAMILY_TLS', '') == '1':
        return True
    try:
        ac = auth.read_config(cfg.data)
        if ac and auth.tls_entry(ac.get('base_url', '')):
            return True
    except auth.AccessError:
        pass
    return False


def create_server(cfg=None, host='0.0.0.0', port=None, use_tls=None):
    cfg = cfg or RuntimeConfig()
    cfg.ensure_dirs()
    token = _load_or_create_csrf_token(cfg.data)
    bind_port = cfg.port if port is None else int(port)
    want_tls = _should_enable_tls(cfg) if use_tls is None else bool(use_tls)
    if want_tls:
        ssl_ctx = tls.server_context(cfg.data)
        return CleanTLSServer((host, bind_port), FamilyHandler, cfg, token, ssl_ctx)
    return CleanHTTPServer((host, bind_port), FamilyHandler, cfg, token)


def main():
    cfg = RuntimeConfig()
    cfg.ensure_dirs()
    conn = open_rw(cfg.db_path)
    try:
        ensure_schema(conn)
        conn.commit()
    finally:
        conn.close()
    host = os.environ.get('HOST', '0.0.0.0')
    want_tls = _should_enable_tls(cfg)
    server = create_server(cfg, host=host, port=cfg.port, use_tls=want_tls)
    scheme = 'https' if isinstance(server, CleanTLSServer) else 'http'
    print(f'Family Learning v{VERSION} listening on {scheme}://{host}:{cfg.port}/', flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
