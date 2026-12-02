"""python3 test_http_cache.py: synthetic HTTP cache and fresh-data checks."""
from collections import OrderedDict
from contextlib import contextmanager
import copy
import gzip
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

import app


def check():
    with tempfile.TemporaryDirectory(prefix='synthetic-http-cache-') as folder:
        root = Path(folder)
        data = root / 'private'
        data.mkdir()
        files = ('index.html', 'app.js', 'reading.js', 'calendar.js', 'child-access.js',
                 'learning.js', 'study.js', 'homework-input.js', 'settings.js', 'guided.js', 'teachers.js', 'goals.js', 'wrong-review.js', 'topic-diagnosis.js', 'startup.js', 'ui.css', 'learning.css', 'study.css', 'homework-input.css', 'teachers.css', 'wrong-review.css', 'growth-world.js',
                 'vendor/three.module.min.js', 'vendor/three.core.min.js',
                 'child.html', 'child.js', 'child.css')
        for name in files:
            path = root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((('/* synthetic ' + name + ' */\n') * 200).encode())
        (root / '家庭运行规则.md').write_text('| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n')
        (root / '跟踪台账.md').write_text('| T01 | 示例甲 | 虚构阅读 | 无截止 | 待跟进 | 示例来源 | 一起读 |\n')
        (data / 'attachments').mkdir()
        (data / 'attachments' / 'example.txt').write_bytes(b'synthetic private original')
        with patch.multiple(app, ROOT=root, DATA=data, DB=data / 'family.sqlite3'), patch.dict(os.environ, {
                'FAMILY_HOST': 'family.example.invalid', 'FAMILY_USER': 'parent@example.invalid'}):
            app.prepare_assets()
            server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(path, headers=None, obj=None):
                conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                try:
                    body = json.dumps(obj).encode() if obj is not None else None
                    conn.request('POST' if obj is not None else 'GET', path, body, headers or {})
                    response = conn.getresponse()
                    return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
                finally:
                    conn.close()

            try:
                etag = ''
                for path, name in (('/ui.css', 'ui.css'), ('/child/child.js', 'child.js')):
                    original = (root / name).read_bytes()
                    status, headers, body = request(path, {'Accept-Encoding': 'gzip'})
                    assert status == 200 and headers['content-encoding'] == 'gzip'
                    assert gzip.decompress(body) == original and len(body) < len(original)
                    assert headers['cache-control'] == 'private, no-cache'
                    assert headers['vary'].lower() == 'accept-encoding'
                    assert headers['x-content-type-options'] == 'nosniff'
                    assert headers['x-frame-options'] == 'DENY'
                    csp = headers['content-security-policy']
                    assert "frame-ancestors 'none'" in csp
                    assert ("'unsafe-inline'" not in csp) if path.startswith('/child/') else ("'unsafe-inline'" in csp)
                    etag = headers['etag']
                    assert etag.startswith('W/"') and etag.endswith('"')
                    for accept in ('gzip;q=0', 'gzip;q=0, *;q=1', 'gzip ; q=0, *;q=1'):
                        status, plain, body = request(path, {'Accept-Encoding': accept})
                        assert status == 200 and 'content-encoding' not in plain and body == original
                        assert plain['etag'] == etag
                    status, unchanged, body = request(path, {'Accept-Encoding': 'gzip', 'If-None-Match': etag})
                    assert status == 304 and body == b'' and 'content-length' not in unchanged
                    assert unchanged['etag'] == etag and unchanged['cache-control'] == 'private, no-cache'
                    assert unchanged['content-security-policy'] == csp

                status, _, body = request('/app.bundle.js', {'Accept-Encoding': 'gzip'})
                names = ('app.js', 'reading.js', 'calendar.js', 'child-access.js', 'learning.js', 'study.js', 'homework-input.js', 'settings.js', 'guided.js', 'teachers.js', 'goals.js', 'wrong-review.js', 'topic-diagnosis.js')
                expected = b'(()=>{\n' + b'\n;\n'.join((root / name).read_bytes() for name in names) + b'\n})();\n'
                assert status == 200 and gzip.decompress(body) == expected

                status, before, _ = request('/ui.css')
                replacement = root / 'replacement.css'
                replacement.write_bytes(b'/* replaced synthetic stylesheet */' * 100)
                replacement.replace(root / 'ui.css')
                status, after, body = request('/ui.css', {'If-None-Match': before['etag']})
                assert status == 200 and after['etag'] != before['etag'] and body == (root / 'ui.css').read_bytes()
                other = root / 'other-root'
                other.mkdir()
                (other / 'ui.css').write_bytes(b'other synthetic installation')
                with patch.object(app, 'ROOT', other):
                    status, _, body = request('/ui.css', {'If-None-Match': after['etag']})
                    assert status == 200 and body == b'other synthetic installation'

                for path in ('/ui.css', '/child/child.js', '/api/state'):
                    status, denied, _ = request(path, {'Host': 'untrusted.example.invalid', 'If-None-Match': etag})
                    assert status == 403 and denied['cache-control'] == 'no-store'
                status, denied, _ = request('/child/api/state', {'If-None-Match': etag})
                assert status == 401 and denied['cache-control'] == 'no-store'

                status, private, body = request('/api/state', {'If-None-Match': etag})
                state = json.loads(body)
                assert status == 200 and private['cache-control'] == 'no-store' and not state['records']
                status, packed, body = request('/api/state', {'Accept-Encoding': 'gzip'})
                assert status == 200 and packed['cache-control'] == 'no-store' and 'etag' not in packed
                assert packed['content-encoding'] == 'gzip' and json.loads(gzip.decompress(body)) == state
                status, plain, body = request('/api/state', {'Accept-Encoding': 'gzip;q=0'})
                assert status == 200 and 'content-encoding' not in plain and json.loads(body) == state
                status, saved, _ = request('/api/record', {'X-Family-Token': state['token']},
                    dict(child='示例甲', day='2026-09-08', category='家长观察', title='虚构的新记录', note='只用于检查'))
                assert status == 200 and saved['cache-control'] == 'no-store'
                status, _, body = request('/api/state', {'If-None-Match': etag})
                assert status == 200 and json.loads(body)['records'][0]['title'] == '虚构的新记录'
                status, packed, body = request('/api/state', {'Accept-Encoding': 'gzip'})
                assert packed['cache-control'] == 'no-store' and json.loads(gzip.decompress(body))['records'][0]['title'] == '虚构的新记录'
                (root / '跟踪台账.md').write_text('| T02 | 示例甲 | 外部更新的虚构事项 | 无截止 | 待跟进 | 示例来源 | 一起读 |\n')
                status, _, body = request('/api/state')
                assert status == 200 and [task['id'] for task in json.loads(body)['tasks']] == ['T02']
                status, private, body = request('/attachment/example.txt', {'If-None-Match': etag, 'Accept-Encoding': 'gzip'})
                assert status == 200 and private['cache-control'] == 'no-store'
                assert 'etag' not in private and 'content-encoding' not in private and body == b'synthetic private original'
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
    print('HTTP cache, access boundaries and immediate data freshness: OK')


def check_listen_queue():
    # Real loopback TCP, nothing mocked: while the accept loop is held (a busy server), a page's
    # burst of asset connections must wait in the kernel queue instead of being reset or dropped.
    held = threading.Event()

    class Held(app.ThreadingHTTPServer):
        def get_request(self):
            held.wait(10)
            return super().get_request()

    assert app.TLSServer.request_queue_size == app.ThreadingHTTPServer.request_queue_size
    server = Held(('127.0.0.1', 0), app.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connections = []
    try:
        for _ in range(24):
            conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            conn.connect()
            conn.putrequest('GET', '/startup.js')
            conn.endheaders()
            connections.append(conn)
        held.set()
        for conn in connections:
            response = conn.getresponse()
            assert response.status == 200 and response.read() == (app.ROOT / 'startup.js').read_bytes()
    finally:
        held.set()
        for conn in connections:
            conn.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    print('Listen queue keeps a held burst of 24 asset connections: OK')


def _wait_until(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, 'synthetic barrier was not reached'
        time.sleep(0.002)


class _Gate:
    """A fictional expensive projection: counts every computation and holds it until released."""

    def __init__(self, value):
        self.value, self.calls, self.lock = value, 0, threading.Lock()
        self.entered, self.release = threading.Event(), threading.Event()

    def __call__(self):
        with self.lock:
            self.calls += 1
        self.entered.set()
        assert self.release.wait(5), 'synthetic computation was never released'
        if isinstance(self.value, Exception):
            raise self.value
        return copy.deepcopy(self.value)


def _readers(count, call):
    results, threads = [None] * count, []

    def run(index):
        try:
            results[index] = ('ok', call())
        except Exception as error:
            results[index] = ('error', error)
    for index in range(count):
        threads.append(threading.Thread(target=run, args=(index,), daemon=True))
        threads[-1].start()
    return threads, results


def _join(threads):
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive(), 'a synthetic reader is still waiting'


@contextmanager
def _isolated_projection_cache():
    before = set(threading.enumerate())
    with tempfile.TemporaryDirectory(prefix='synthetic-cold-projection-') as folder, \
            patch.multiple(app, DB=Path(folder) / 'family.sqlite3', _PROJ_CACHE=OrderedDict(), _PROJ_INFLIGHT={},
                           _PROJ_REFRESHING=set(), _PROJ_GENERATION=0, _PROJ_WARMING=False,
                           _PROJ_STATS={'hits': 0, 'misses': 0, 'stale': 0, 'refreshes': 0, 'refresh_ms_last': 0.0}):
        try:
            yield
        finally:
            _join(set(threading.enumerate()) - before)   # every warm/refresh/reader this check started has ended


def check_cold_projection_coalesce():
    value = {'records': [{'title': '虚构记录', 'tags': ['示例']}], 'nested': {'items': [1, 2]}}
    body = json.dumps(value, ensure_ascii=False).encode()
    same = ('synthetic', '示例甲', '2026-09-08')
    for serialize in (False, True):
        with _isolated_projection_cache():
            compute = _Gate(value)
            threads, results = _readers(6, lambda: app._cached_projection(*same, compute, serialize=serialize))
            _wait_until(lambda: app._PROJ_STATS['misses'] == 6)
            compute.release.set()
            _join(threads)
            assert compute.calls == 1 and [kind for kind, _ in results] == ['ok'] * 6
            payloads = [payload for _, payload in results]
            if serialize:
                assert payloads == [body] * 6
            else:
                assert payloads == [value] * 6 and len({id(p['nested']['items']) for p in payloads}) == 6
                payloads[0]['nested']['items'].append('changed by one caller')
                payloads[1]['records'][0]['tags'].clear()
                assert payloads[2:] == [value] * 4
            assert len(app._PROJ_CACHE) == 1 and not app._PROJ_INFLIGHT
            assert app._cached_projection(*same, compute, serialize=serialize) == (body if serialize else value)
            assert compute.calls == 1

    with _isolated_projection_cache():   # the warm rebuild a clear starts is shared by the reads that follow it
        warm = _Gate(value)
        with patch.object(app, 'snapshot', warm):
            app._clear_projection_cache()
            assert warm.entered.wait(5)
            threads, results = _readers(6, lambda: app._cached_projection('state', None, None, app.snapshot, serialize=True))
            _wait_until(lambda: app._PROJ_STATS['misses'] == 7)
            warm.release.set()
            _join(threads)
            _wait_until(lambda: not app._PROJ_INFLIGHT)
            assert warm.calls == 1 and results == [('ok', body)] * 6 and len(app._PROJ_CACHE) == 1

    with _isolated_projection_cache():   # other keys never wait for a held one
        held = _Gate(value)
        first, first_results = _readers(1, lambda: app._cached_projection(*same, held))
        assert held.entered.wait(5)
        others = []
        for key, write in ((('synthetic', '示例乙', '2026-09-08'), False), (('synthetic', '示例甲', '2026-09-09'), False),
                           (same, True)):
            if write:
                app.DB.write_bytes(b'synthetic committed write')   # a new database signature
            free = _Gate({'key': list(key)})
            free.release.set()
            threads, results = _readers(1, lambda: app._cached_projection(*key, free))
            _join(threads)
            assert results == [('ok', {'key': list(key)})] and free.calls == 1
            others.append(free)
        assert not held.release.is_set() and held.calls == 1
        held.release.set()
        _join(first)
        assert first_results == [('ok', value)]
        assert app._cached_projection(*same, others[-1]) == {'key': list(same)} and others[-1].calls == 1

    with _isolated_projection_cache():   # a failure reaches every waiter and leaves nothing behind to retry against
        failing = _Gate(ValueError('synthetic projection failure'))
        threads, results = _readers(6, lambda: app._cached_projection(*same, failing, serialize=True))
        _wait_until(lambda: app._PROJ_STATS['misses'] == 6)
        failing.release.set()
        _join(threads)
        assert failing.calls == 1 and all(kind == 'error' and isinstance(error, ValueError) for kind, error in results)
        assert not app._PROJ_INFLIGHT and not app._PROJ_CACHE
        retry = _Gate(value)
        retry.release.set()
        threads, results = _readers(1, lambda: app._cached_projection(*same, retry, serialize=True))
        _join(threads)
        assert results == [('ok', body)] and retry.calls == 1 and failing.calls == 1 and len(app._PROJ_CACHE) == 1

    with _isolated_projection_cache(), patch.object(app, 'snapshot', lambda: {'warm': True}):
        old = _Gate({'version': 'before clear'})   # a computation from before a clear neither serves nor overwrites a later read
        first, first_results = _readers(1, lambda: app._cached_projection(*same, old, serialize=True))
        assert old.entered.wait(5)
        app._clear_projection_cache()
        new = _Gate({'version': 'after clear'})
        second, second_results = _readers(1, lambda: app._cached_projection(*same, new, serialize=True))
        assert new.entered.wait(5)
        new.release.set()
        _join(second)
        old.release.set()
        _join(first)
        assert first_results == [('ok', b'{"version": "before clear"}')]
        assert second_results == [('ok', b'{"version": "after clear"}')]
        assert app._cached_projection(*same, new, serialize=True) == b'{"version": "after clear"}' and new.calls == 1

    with _isolated_projection_cache():   # clears during a held warm rebuild start no second warmer; the older generation
        warms = [_Gate({'warm': 1}), _Gate({'warm': 2})]   # that finishes last is never stored, then the newest is rebuilt
        order = iter(warms)
        with patch.object(app, 'snapshot', lambda: next(order)()):
            app._clear_projection_cache()
            assert warms[0].entered.wait(5)
            for _ in range(5):
                app._clear_projection_cache()
            assert _warmers() == 1 and warms[0].calls == 1 and not warms[1].entered.is_set()
            warms[0].release.set()
            assert warms[1].entered.wait(5)
            assert not app._PROJ_CACHE and _warmers() == 1   # the older rebuild finished last and stored nothing
            warms[1].release.set()
            _wait_until(lambda: not app._PROJ_WARMING)
        assert [entry[1] for entry in app._PROJ_CACHE.values()] == [b'{"warm": 2}'] and app._PROJ_GENERATION == 6
        assert warms[0].calls == 1 and warms[1].calls == 1

    with _isolated_projection_cache():   # a warm whose database moved under it stores nothing; a failed warm is logged,
        held = _Gate({'warm': 'before write'})   # not retried by itself, and the next clear rebuilds
        with patch.object(app, 'snapshot', held):
            app._clear_projection_cache()
            assert held.entered.wait(5)
            app.DB.write_bytes(b'synthetic committed write')   # a new database signature, no clear
            held.release.set()
            _wait_until(lambda: not app._PROJ_WARMING)
        assert held.calls == 1 and not app._PROJ_CACHE and not app._PROJ_INFLIGHT
        failing = _Gate(ValueError('synthetic warm failure'))
        failing.release.set()
        with patch.object(app, 'snapshot', failing), patch.object(app.traceback, 'print_exc') as logged:
            app._clear_projection_cache()
            _wait_until(lambda: not app._PROJ_WARMING)
        assert failing.calls == 1 and logged.call_count == 1 and not app._PROJ_CACHE and not app._PROJ_INFLIGHT
        recovered = _Gate(value)
        recovered.release.set()
        with patch.object(app, 'snapshot', recovered):
            app._clear_projection_cache()
            _wait_until(lambda: not app._PROJ_WARMING)
            assert app._cached_projection('state', None, None, app.snapshot, serialize=True) == body
        assert recovered.calls == 1 and failing.calls == 1 and app._PROJ_GENERATION == 3

    with _isolated_projection_cache():   # the 8-entry bound and the stale-while-revalidate TTL path are unchanged
        for index in range(9):
            fill = _Gate({'day': index})
            fill.release.set()
            app._cached_projection('synthetic', '示例甲', f'2026-09-{index + 1:02d}', fill, serialize=True)
        assert [key[2] for key in app._PROJ_CACHE] == [f'2026-09-{index:02d}' for index in range(2, 10)]
        refresh = _Gate({'day': 'refreshed'})
        with patch.object(app, '_PROJ_TTL', -1.0):
            stale = [app._cached_projection('synthetic', '示例甲', '2026-09-09', refresh, serialize=True) for _ in range(3)]
            assert stale == [b'{"day": 8}'] * 3 and refresh.entered.wait(5) and app._PROJ_STATS['stale'] == 3
            refresh.release.set()
            _wait_until(lambda: not app._PROJ_REFRESHING)
        assert refresh.calls == 1 and app._PROJ_STATS['refreshes'] == 1 and len(app._PROJ_CACHE) == 8
        assert app._cached_projection('synthetic', '示例甲', '2026-09-09', refresh, serialize=True) == b'{"day": "refreshed"}'
        assert refresh.calls == 1
    print('Cold projection reads share one computation; clears, signatures, failures, TTL and bound hold: OK')


def _warmers():
    return sum(thread.name == 'projection-warmer' and thread.is_alive() for thread in threading.enumerate())


def check_refused_posts_never_warm():
    # The actual Handler over loopback with a held fictional snapshot: a POST refused by authorization, bridge
    # authorization or CSRF starts no rebuild; a burst of accepted POSTs shares one warmer; a read after them computes the
    # newest generation itself instead of joining the held pre-write one, and the old one is never stored.
    value = {'fictional': True}
    gate = _Gate(value)
    with _isolated_projection_cache(), tempfile.TemporaryDirectory(prefix='synthetic-refused-post-') as folder, \
            patch.object(app, 'DATA', Path(folder)), patch.object(app, 'snapshot', gate), \
            patch.dict(os.environ, {'FAMILY_PRINT_BRIDGE_TOKEN': 'fictional-bridge-secret'}):
        server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()

        def call(method, path, headers=None, body=None):
            conn = HTTPConnection('127.0.0.1', server.server_port, timeout=10)
            try:
                conn.request(method, path, body, headers or {})
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        try:
            csrf = (403, {'error': '连接已更新，请重试当前操作。填写已保留。', 'code': 'csrf_expired', 'token': app.TOKEN})
            for _ in range(6):
                assert call('POST', '/api/task', {'X-Family-Token': 'fictional-invalid-token'}, b'{}') == csrf
            assert call('POST', '/api/print/bridge/claim', {'Authorization': 'Bearer fictional-wrong'}, b'{}') == \
                (403, {'error': '打印桥接未授权'})
            assert call('POST', '/api/task', {'X-Family-Token': app.TOKEN, 'X-Child-CSRF': 'fictional'}, b'{}')[0] == 403
            assert call('POST', '/api/task', {'X-Family-Token': app.TOKEN, 'Host': 'untrusted.example.invalid'}, b'{}')[0] == 403
            assert gate.calls == 0 and app._PROJ_GENERATION == 0 and _warmers() == 0 and not app._PROJ_WARMING
            assert call('POST', '/api/task', {'X-Family-Token': app.TOKEN}, b'')[0] == 400   # accepted, then refused as empty
            assert gate.entered.wait(5) and app._PROJ_GENERATION == 2
            for _ in range(5):
                assert call('POST', '/api/task', {'X-Family-Token': app.TOKEN}, b'')[0] == 400
            assert gate.calls == 1 and _warmers() == 1 and app._PROJ_GENERATION == 12
            got = []
            reader = threading.Thread(target=lambda: got.append(call('GET', '/api/state')), daemon=True)
            reader.start()
            _wait_until(lambda: gate.calls == 2)
            gate.release.set()
            reader.join(10)
            assert got == [(200, value)]
            _wait_until(lambda: not app._PROJ_WARMING)
            assert gate.calls == 2 and not app.DB.exists()
            assert [entry[1] for entry in app._PROJ_CACHE.values()] == [json.dumps(value).encode()]
        finally:
            gate.release.set()
            server.shutdown()
            server.server_close()
            serving.join(5)
    print('Refused POSTs start no rebuild; accepted bursts share one warmer; a later read is fresh: OK')


if __name__ == '__main__':
    check_cold_projection_coalesce()
    check_refused_posts_never_warm()
    check()
    check_listen_queue()
