"""Unified, bounded AI & local WhisperKit ASR client.

100% compatible with existing `private/model.json`, `FAMILY_LLM_*` env vars,
`FAMILY_ASR_URL` (local WhisperKit), and SQLite `llm_usage_ledger`.
Zero external dependencies (Python stdlib only).
"""
import base64
import datetime as dt
from http.client import HTTPException
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import wave

from .config import TZ, atomic_write_json, raw_json_bytes, sha256_hex
from .db import ensure_schema, open_read_only, open_rw
from . import storage


MODEL_ENV = {
    'base_url': 'FAMILY_LLM_BASE_URL',
    'model': 'FAMILY_LLM_MODEL',
    'light_model': 'FAMILY_LLM_LIGHT_MODEL',
    'api_key': 'FAMILY_LLM_API_KEY',
    'reasoning_effort': 'FAMILY_LLM_REASONING_EFFORT',
    'light_reasoning_effort': 'FAMILY_LLM_LIGHT_REASONING_EFFORT',
}
REASONING_EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
MODEL_FILE_SHAPES = (
    frozenset(('base_url', 'model', 'api_key', 'reasoning_effort')),
    frozenset(('base_url', 'model', 'light_model', 'api_key', 'reasoning_effort')),
    frozenset(('base_url', 'model', 'light_model', 'api_key', 'reasoning_effort', 'light_reasoning_effort')),
)
AUDIO_TYPES = {
    'audio/wav': 'wav', 'audio/mpeg': 'mp3', 'audio/mp4': 'm4a',
    'audio/webm': 'webm', 'audio/ogg': 'ogg',
}
MAX_INPUT = 20 * 1024 * 1024
MAX_RESPONSE = 2 * 1024 * 1024


class LLMUnavailable(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'redirect blocked', headers, fp)


def environment_model():
    return any(name in os.environ for name in MODEL_ENV.values())


def model_values(data_path):
    if environment_model():
        return {**{k: os.environ.get(v, '').strip() for k, v in MODEL_ENV.items()}, 'origin': 'environment'}
    path = Path(data_path) / 'model.json'
    if not path.exists():
        return {**{k: '' for k in MODEL_ENV}, 'origin': 'none'}
    try:
        raw = raw_json_bytes(path, 16384)
        obj = json.loads(raw)
        if not isinstance(obj, dict) or set(obj) not in MODEL_FILE_SHAPES:
            raise ValueError()
        obj.setdefault('light_model', '')
        obj.setdefault('light_reasoning_effort', '')
        validate_model(obj, allow_empty=True)
        return {**obj, 'origin': 'file'}
    except Exception:
        raise LLMUnavailable('模型配置无法读取，请核对 private/model.json') from None


def validate_model(config, allow_empty=False):
    if not isinstance(config, dict):
        raise LLMUnavailable('模型配置格式不正确')
    base = str(config.get('base_url', '')).strip().rstrip('/')
    model = str(config.get('model', '')).strip()
    light = str(config.get('light_model', '')).strip()
    effort = str(config.get('reasoning_effort', '')).strip()
    light_effort = str(config.get('light_reasoning_effort', '')).strip()
    if effort not in ('', *REASONING_EFFORTS) or light_effort not in ('', *REASONING_EFFORTS):
        raise LLMUnavailable('模型推理参数不正确')
    if not base and not model and not light and allow_empty:
        return None
    if not base or not model:
        raise LLMUnavailable('尚未配置模型服务；本地功能仍可正常使用')
    parsed = urlsplit(base)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.port == 0:
        raise LLMUnavailable('模型服务地址格式不正确')
    endpoint = (
        base if parsed.path.rstrip('/').endswith('/responses')
        else base + ('/v1' if not parsed.path else '') + '/chat/completions'
    )
    return endpoint, model


def model_state(data_path):
    """Public-safe model configuration summary (never leaks api_key)."""
    try:
        raw = raw_json_bytes(Path(data_path) / 'model.json', 16384)
    except Exception:
        return dict(configured=False, origin='file', base_url='', model='', light_model='',
                    has_api_key=False, revision='', error='模型配置不可读')
    try:
        cfg = model_values(data_path)
        validate_model(cfg, allow_empty=cfg['origin'] != 'environment')
        err = ''
    except LLMUnavailable as e:
        cfg = {**{k: '' for k in MODEL_ENV}, 'origin': 'environment' if environment_model() else 'file'}
        err = str(e)
    return dict(
        revision=sha256_hex(raw),
        origin=cfg['origin'],
        base_url=cfg['base_url'],
        model=cfg['model'],
        light_model=cfg.get('light_model', ''),
        reasoning_effort=cfg.get('reasoning_effort', ''),
        light_reasoning_effort=cfg.get('light_reasoning_effort', ''),
        has_api_key=bool(cfg.get('api_key')),
        configured=bool(cfg.get('base_url') and cfg.get('model') and not err),
        error=err,
    )


def save_model(data_path, obj):
    """Save parent-updated model settings to private/model.json."""
    if environment_model():
        raise LLMUnavailable('当前模型由环境变量管理，网页端不覆盖')
    path = Path(data_path) / 'model.json'
    try:
        cur = model_values(data_path)
    except LLMUnavailable:
        cur = {k: '' for k in MODEL_ENV}
    for k in ('base_url', 'model', 'light_model', 'api_key', 'reasoning_effort', 'light_reasoning_effort'):
        if k in obj and isinstance(obj[k], str):
            val = obj[k].strip()
            if k != 'api_key' or val:
                cur[k] = val
    if obj.get('clear_api_key'):
        cur['api_key'] = ''
    wanted = {k: cur.get(k, '') for k in ('base_url', 'model', 'light_model', 'api_key', 'reasoning_effort')}
    if cur.get('light_reasoning_effort'):
        wanted['light_reasoning_effort'] = cur['light_reasoning_effort']
    validate_model(wanted, allow_empty=True)
    atomic_write_json(path, wanted)
    return model_state(data_path)


def image_data_url(raw_bytes, mime):
    resized, out_mime = storage.prepare_vision_image(raw_bytes, mime)
    b64 = base64.b64encode(resized).decode('ascii')
    return f'data:{out_mime};base64,{b64}'


def _extract_json_text(text):
    """Tolerate markdown ```json fences or brief preamble around structured JSON replies."""
    s = str(text or '').strip()
    if s.startswith('```'):
        s = re.sub(r'^```[a-zA-Z0-9_-]*\s*', '', s)
        s = re.sub(r'\s*```$', '', s).strip()
    try:
        return json.loads(s)
    except ValueError:
        start = s.find('{')
        end = s.rfind('}')
        if start >= 0 and end > start:
            return json.loads(s[start:end + 1])
        raise


def _daily_budget_exceeded(db_path):
    """Hard daily LLM call fuse to prevent runaway bills (configurable via FAMILY_LLM_DAILY_LIMIT)."""
    if not db_path:
        return False
    try:
        limit = int(os.environ.get('FAMILY_LLM_DAILY_LIMIT', '120') or '120')
    except ValueError:
        limit = 120
    if limit <= 0:
        return False
    conn = open_read_only(db_path)
    if conn is None:
        return False
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_usage_ledger'").fetchone():
            return False
        today_prefix = dt.datetime.now(TZ).date().isoformat() + '%'
        row = conn.execute(
            "SELECT count(*) AS n FROM llm_usage_ledger WHERE started_at LIKE ? AND state='ok'",
            (today_prefix,),
        ).fetchone()
        return int(row['n']) >= limit
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _ledger_record(db_path, task, model, protocol, state, elapsed_ms, usage=(None, None, None), reported=None):
    if not db_path:
        return
    try:
        conn = open_rw(db_path, enter_wal=False)
        try:
            ensure_schema(conn)
            conn.execute(
                '''INSERT INTO llm_usage_ledger
                   (started_at, task, model, reported_model, protocol, state, elapsed_ms, input_tokens, output_tokens, total_tokens)
                   VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (dt.datetime.now(TZ).isoformat(timespec='seconds'), task, model, reported, protocol,
                 state, int(elapsed_ms), usage[0], usage[1], usage[2]),
            )
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        pass


def health_alert(data_path, db_path):
    """Read-only (0-DDL) check: warn parent immediately if the configured LLM API key is failing."""
    st = model_state(data_path)
    if not st.get('configured'):
        return ''
    conn = open_read_only(db_path)
    if conn is None:
        return ''
    mpath = Path(data_path) / 'model.json'
    model_mtime = 0.0
    if mpath.is_file():
        try:
            model_mtime = mpath.stat().st_mtime
        except OSError:
            model_mtime = 0.0

    def _parse_ts(val):
        if not val:
            return 0.0
        try:
            d = dt.datetime.fromisoformat(str(val))
            if d.tzinfo is None:
                d = d.replace(tzinfo=TZ)
            return d.timestamp()
        except ValueError:
            return 0.0

    try:
        # Check if a newer successful LLM call occurred in llm_usage_ledger
        latest_ok_ts = 0.0
        latest_row = None
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_usage_ledger'").fetchone():
            ok_row = conn.execute(
                "SELECT started_at FROM llm_usage_ledger WHERE state='ok' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if ok_row is not None:
                latest_ok_ts = _parse_ts(ok_row['started_at'])
            latest_row = conn.execute(
                'SELECT started_at, task, state FROM llm_usage_ledger ORDER BY id DESC LIMIT 1'
            ).fetchone()

        # 1. Background worker recorded 401/403 auth failure
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_runtime'").fetchone():
            row = conn.execute('SELECT state, last_run, last_error FROM agent_runtime WHERE id=1').fetchone()
            if row is not None:
                err = str(row['last_error'] or '')
                if any(tok in err for tok in ('401', '403', 'Unauthorized', '鉴权失败')):
                    last_ts = _parse_ts(row['last_run'])
                    cleared_by_edit = bool(model_mtime and last_ts and model_mtime > last_ts + 1)
                    cleared_by_ok = bool(latest_ok_ts and last_ts and latest_ok_ts > last_ts + 1)
                    if not cleared_by_edit and not cleared_by_ok:
                        return 'AI 模型接口鉴权失败（HTTP 401/403，API Key 可能已过期），识图与群摘要已暂退本地模式，请去「营地与设置」更新密钥'

        # 2. Interactive photo/practice/test call failed after the latest model.json edit
        if latest_row is not None and latest_row['state'] in ('auth_failed', 'failed'):
            fail_ts = _parse_ts(latest_row['started_at'])
            cleared_by_edit = bool(model_mtime and fail_ts and model_mtime > fail_ts + 1)
            if not cleared_by_edit:
                if latest_row['state'] == 'auth_failed':
                    return 'AI 模型接口鉴权失败（HTTP 401/403，API Key 可能已过期），识图与出题已暂退本地模式，请去「营地与设置」更新密钥'
                task_name = str(latest_row['task'] or '')
                if task_name.startswith(('family_m6_', 'family_m7_', 'model_connection_test')):
                    return 'AI 模型最近一次调用失败，识图与出题已暂退本地模式，请去「营地与设置」核对接口并点「测试模型连接」'
        return ''
    except sqlite3.Error:
        return ''
    finally:
        conn.close()


def test_connection(data_path, db_path=None, timeout=12):
    """Bounded 1-shot connectivity & API-key verification for the configured primary model (never leaks api_key)."""
    try:
        cfg = model_values(data_path)
        endpoint, model = validate_model(cfg)
    except LLMUnavailable as e:
        return {'ok': False, 'error': str(e)}

    responses_api = endpoint.endswith('/responses')
    proto = 'responses' if responses_api else 'chat'
    effort = cfg.get('reasoning_effort', '')
    is_reasoning = bool(effort and effort != 'none') or bool(re.match(r'^(o[1-9]|gpt-5)', model.lower()))
    if responses_api:
        body = {'model': model, 'input': 'Reply OK', 'max_output_tokens': 32, 'stream': False, 'store': False}
        if not is_reasoning:
            body['temperature'] = 0
        if effort:
            body['reasoning'] = {'effort': effort}
    else:
        body = {
            'model': model,
            'messages': [{'role': 'user', 'content': 'Reply OK'}],
            'max_tokens': 32,
            'stream': False,
        }
        if not is_reasoning:
            body['temperature'] = 0
        if effort:
            body['reasoning_effort'] = effort

    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if cfg.get('api_key'):
        headers['Authorization'] = 'Bearer ' + cfg['api_key']
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    started = time.monotonic()
    try:
        req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode('utf-8'), headers=headers, method='POST')
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(65536)
        elapsed = (time.monotonic() - started) * 1000
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError('expected JSON object')
        reported = str(result.get('model') or model)
        _ledger_record(db_path, 'model_connection_test', model, proto, 'ok', elapsed, reported=reported)
        return {
            'ok': True,
            'model': reported,
            'elapsed_ms': int(elapsed),
            'message': f'连接成功（{reported}，耗时 {int(elapsed)} ms），识图与出题已就绪！',
        }
    except HTTPError as e:
        elapsed = (time.monotonic() - started) * 1000
        detail = ''
        try:
            eb = e.read(1024).decode('utf-8', 'ignore')
            ej = json.loads(eb)
            if isinstance(ej, dict):
                err_obj = ej.get('error')
                if isinstance(err_obj, dict):
                    detail = str(err_obj.get('message') or err_obj.get('code') or '')[:120]
                elif isinstance(err_obj, str):
                    detail = err_obj[:120]
        except Exception:
            pass
        if e.code in (401, 403):
            _ledger_record(db_path, 'model_connection_test', model, proto, 'auth_failed', elapsed)
            return {
                'ok': False,
                'status': e.code,
                'error': f'模型鉴权失败（HTTP {e.code}），API Key 无效或已过期，请更换密钥并重新保存' + (f'（{detail}）' if detail else ''),
            }
        _ledger_record(db_path, 'model_connection_test', model, proto, 'failed', elapsed)
        return {
            'ok': False,
            'status': e.code,
            'error': f'模型接口返回 HTTP {e.code}' + (f'：{detail}' if detail else '，请检查模型名与接口地址'),
        }
    except (URLError, TimeoutError, OSError, HTTPException, ValueError) as e:
        elapsed = (time.monotonic() - started) * 1000
        _ledger_record(db_path, 'model_connection_test', model, proto, 'failed', elapsed)
        return {'ok': False, 'error': f'模型接口连接失败：{e}'}


def usage_summary(db_path):
    """Read-only usage summary from llm_usage_ledger (0-DDL)."""
    conn = open_read_only(db_path)
    if conn is None:
        return dict(total_calls=0, total_tokens=0)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_usage_ledger'").fetchone():
            return dict(total_calls=0, total_tokens=0)
        row = conn.execute(
            "SELECT count(*) AS n, coalesce(sum(total_tokens),0) AS tok FROM llm_usage_ledger WHERE state='ok'"
        ).fetchone()
        return dict(total_calls=int(row['n']), total_tokens=int(row['tok']))
    finally:
        conn.close()


def chat_json(messages, schema, task_name, *, data_path, db_path=None, use_light=False, timeout=60, max_tokens=3000):
    """Send bounded structured-JSON request to configured OpenAI-compatible or Responses endpoint.

    Hardened with:
    - Daily call budget fuse
    - Reasoning-model temperature compatibility (omits temperature when active reasoning_effort is set)
    - 1 bounded transient retry on HTTP 429/502/503/504 or socket timeout
    - Automatic fallback from strict json_schema to json_object if an OpenAI-compatible provider returns 400
    - Markdown JSON fence stripping
    """
    if _daily_budget_exceeded(db_path):
        raise LLMUnavailable('今日 AI 调用次数已达安全上限，已自动切换本地极速模式保护账单')

    cfg = model_values(data_path)
    endpoint, model = validate_model(cfg)
    if use_light and cfg.get('light_model'):
        model = cfg['light_model']
    responses_api = endpoint.endswith('/responses')
    effort = cfg.get('light_reasoning_effort' if use_light else 'reasoning_effort', '')
    is_reasoning_model = bool(effort and effort != 'none') or bool(re.match(r'^(o[1-9]|gpt-5)', model.lower()))

    def _build_body(use_strict_schema=True):
        if responses_api:
            inputs = []
            for m in messages:
                content = m['content']
                if isinstance(content, list):
                    parts = []
                    for p in content:
                        if p['type'] == 'text':
                            parts.append(dict(type='input_text', text=p['text']))
                        elif p['type'] == 'image_url':
                            parts.append(dict(type='input_image', image_url=p['image_url']['url']))
                    content = parts
                inputs.append(dict(role=m['role'], content=content))
            b = dict(
                model=model, input=inputs,
                max_output_tokens=max_tokens, stream=False, store=False,
            )
            if use_strict_schema:
                b['text'] = dict(format=dict(type='json_schema', name=task_name, strict=True, schema=schema))
            else:
                b['text'] = dict(format=dict(type='json_object'))
            if not is_reasoning_model:
                b['temperature'] = 0
            if effort:
                b['reasoning'] = dict(effort=effort)
            return b

        b = dict(
            model=model, messages=messages,
            max_tokens=max_tokens, stream=False,
        )
        if use_strict_schema:
            b['response_format'] = dict(type='json_schema', json_schema=dict(name=task_name, strict=True, schema=schema))
        else:
            b['response_format'] = dict(type='json_object')
        if not is_reasoning_model:
            b['temperature'] = 0
        if effort:
            b['reasoning_effort'] = effort
        return b

    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if cfg.get('api_key'):
        headers['Authorization'] = 'Bearer ' + cfg['api_key']

    opener = build_opener(ProxyHandler({}), _NoRedirect())
    started = time.monotonic()
    proto = 'responses' if responses_api else 'chat'
    raw = None
    strict_mode = True
    last_err = None

    for attempt in range(2):
        body = _build_body(use_strict_schema=strict_mode)
        try:
            req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode('utf-8'), headers=headers, method='POST')
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_RESPONSE + 1)
            break
        except HTTPError as e:
            last_err = e
            err_body = ''
            try:
                err_body = e.read(1024).decode('utf-8', 'ignore').lower()
            except Exception:
                pass
            # Downgrade strict json_schema -> json_object once if provider rejects schema format
            if e.code == 400 and strict_mode and any(k in err_body for k in ('json_schema', 'response_format', 'strict', 'format')):
                strict_mode = False
                continue
            if e.code in (401, 403):
                _ledger_record(db_path, task_name, model, proto, 'auth_failed', (time.monotonic() - started) * 1000)
                raise LLMError(f'模型鉴权失败（HTTP {e.code}），API Key 可能已过期或无效，请在「营地与设置」更新密钥') from None
            if e.code in (429, 502, 503, 504) and attempt == 0:
                time.sleep(1.2)
                continue
            _ledger_record(db_path, task_name, model, proto, 'failed', (time.monotonic() - started) * 1000)
            raise LLMError(f'模型请求失败：{e}') from None
        except (URLError, TimeoutError, OSError, HTTPException) as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.2)
                continue
            _ledger_record(db_path, task_name, model, proto, 'failed', (time.monotonic() - started) * 1000)
            raise LLMError(f'模型请求失败：{e}') from None

    if raw is None:
        _ledger_record(db_path, task_name, model, proto, 'failed', (time.monotonic() - started) * 1000)
        raise LLMError(f'模型请求失败：{last_err}')

    elapsed = (time.monotonic() - started) * 1000
    if len(raw) > MAX_RESPONSE:
        _ledger_record(db_path, task_name, model, proto, 'failed', elapsed)
        raise LLMError('模型返回内容过大')
    try:
        result = json.loads(raw)
        if responses_api:
            replies = [x for x in result.get('output', []) if x.get('type') == 'message']
            text = ''.join(p.get('text', '') for p in replies[0]['content'] if p.get('type') == 'output_text')
            u = result.get('usage') or {}
            usage = (u.get('input_tokens'), u.get('output_tokens'), u.get('total_tokens'))
        else:
            text = result['choices'][0]['message']['content']
            u = result.get('usage') or {}
            usage = (u.get('prompt_tokens'), u.get('completion_tokens'), u.get('total_tokens'))
        parsed = _extract_json_text(text)
        if not isinstance(parsed, dict):
            raise ValueError('expected JSON object')
    except Exception:
        _ledger_record(db_path, task_name, model, proto, 'failed', elapsed)
        raise LLMError('模型未返回有效结构化 JSON') from None

    _ledger_record(db_path, task_name, model, proto, 'ok', elapsed, usage, result.get('model'))
    return parsed


def transcribe_audio(audio_bytes, mime, *, asr_url='', asr_model='base', language='zh', timeout=60):
    """Transcribe browser or uploaded audio via local WhisperKit ASR (normalizing WebM/MP4/OGG->WAV via ffmpeg)."""
    if not isinstance(audio_bytes, bytes) or not 0 < len(audio_bytes) <= MAX_INPUT:
        raise ValueError('音频为空或超过 20 MB')
    if mime not in AUDIO_TYPES:
        raise ValueError('请使用 WAV、MP3、M4A、WebM 或 OGG 语音')
    endpoint = (asr_url or os.environ.get('FAMILY_ASR_URL', '')).strip()
    model = (asr_model or os.environ.get('FAMILY_ASR_MODEL', 'base')).strip()
    if not endpoint:
        raise LLMUnavailable('尚未配置本地语音转写服务；可直接使用手机/电脑系统语音输入法')

    raw = audio_bytes
    if mime in ('audio/webm', 'audio/mp4', 'audio/ogg'):
        try:
            proc = subprocess.run(
                ['ffmpeg', '-nostdin', '-v', 'error', '-protocol_whitelist', 'pipe',
                 '-i', 'pipe:0', '-t', '181', '-ac', '1', '-ar', '16000', '-f', 's16le', 'pipe:1'],
                input=raw, capture_output=True, check=True, timeout=45,
            )
        except (OSError, subprocess.SubprocessError):
            raise LLMError('录音格式转换失败，请改用系统语音输入法或重试') from None
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(proc.stdout)
        raw = buf.getvalue()
        mime = 'audio/wav'

    boundary = 'family-asr-' + secrets.token_hex(16)
    parts = []
    lang = str(language or 'zh').strip() or 'zh'
    for k, v in (('model', model), ('language', lang), ('response_format', 'json'), ('temperature', '0')):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode('utf-8'))
    parts.extend([
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="rec.{AUDIO_TYPES[mime]}"\r\nContent-Type: {mime}\r\n\r\n'.encode('ascii'),
        raw, f'\r\n--{boundary}--\r\n'.encode('ascii'),
    ])
    headers = {'Content-Type': f'multipart/form-data; boundary={boundary}', 'Accept': 'application/json'}
    api_key = os.environ.get('FAMILY_ASR_API_KEY', '').strip()
    if api_key:
        headers['Authorization'] = 'Bearer ' + api_key

    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        req = Request(endpoint, data=b''.join(parts), headers=headers, method='POST')
        with opener.open(req, timeout=timeout) as resp:
            out = resp.read(MAX_RESPONSE + 1)
    except (HTTPError, URLError, TimeoutError, OSError, HTTPException):
        raise LLMError('本地语音转写服务暂不可达，可直接用系统语音输入法') from None

    try:
        text = json.loads(out).get('text', '')
    except Exception:
        raise LLMError('语音服务未返回有效文字') from None
    if not isinstance(text, str) or not text.strip():
        raise LLMError('未识别到清晰语音，请靠近麦克风重试')
    return text.strip()[:2000]
