"""Secure local upload store (images, audio, PDFs) with MIME sniffing & idempotency.

Exact `uploads` table compatibility with live household production DB.
"""
import datetime as dt
import os
from pathlib import Path
import re
import secrets
from urllib.parse import unquote

from .config import TZ
from .db import ensure_schema, open_read_only, tx


MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MiB
HEX32 = re.compile(r'^[a-f0-9]{32}$')

IMAGE_MIMES = frozenset(('image/jpeg', 'image/png', 'image/webp'))
AUDIO_MIMES = frozenset(('audio/wav', 'audio/mpeg', 'audio/mp4', 'audio/webm', 'audio/ogg'))
DOC_MIMES = frozenset(('application/pdf',))
ALLOWED_MIMES = IMAGE_MIMES | AUDIO_MIMES | DOC_MIMES


class StorageError(ValueError):
    def __init__(self, message, status=400, code='invalid_upload'):
        super().__init__(message)
        self.status = status
        self.code = code


def sniff_mime(head, filename=''):
    """Sniff true MIME from magic bytes (never trust filename extension alone)."""
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if len(head) >= 12 and head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    if len(head) >= 12 and head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        return 'audio/wav'
    if head.startswith(b'ID3') or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return 'audio/mpeg'
    if head.startswith(b'OggS'):
        return 'audio/ogg'
    if head.startswith(b'\x1a\x45\xdf\xa3'):
        return 'audio/webm'
    if len(head) >= 12 and head[4:8] == b'ftyp':
        return 'audio/mp4'
    ext = Path(filename or '').suffix.lower()
    if ext in ('.jpg', '.jpeg'):
        return 'image/jpeg'
    if ext == '.png':
        return 'image/png'
    if ext == '.webp':
        return 'image/webp'
    if ext == '.wav':
        return 'audio/wav'
    if ext == '.webm':
        return 'audio/webm'
    if ext == '.m4a':
        return 'audio/mp4'
    if ext == '.mp3':
        return 'audio/mpeg'
    if ext == '.ogg':
        return 'audio/ogg'
    if ext == '.pdf':
        return 'application/pdf'
    return ''


def _clean_name(encoded_name):
    raw = unquote(str(encoded_name or 'file')).strip()
    name = Path(raw).name[:120]
    name = re.sub(r'[\x00-\x1f\x7f/\\]', '_', name).strip(' .')
    return name or 'upload'


def save_upload(cfg, data_bytes, filename='upload', request_key=None):
    """Persist bytes safely inside cfg.uploads_dir and register in `uploads` table."""
    if not isinstance(data_bytes, (bytes, bytearray)):
        raise StorageError('上传内容格式不正确')
    raw = bytes(data_bytes)
    if not raw:
        raise StorageError('上传文件为空')
    if len(raw) > MAX_UPLOAD_BYTES:
        raise StorageError('单个文件不能超过 20 MB', 413, 'upload_too_large')

    clean = _clean_name(filename)
    mime = sniff_mime(raw[:64], clean)
    if mime not in ALLOWED_MIMES:
        raise StorageError('目前支持图片（JPG/PNG/WebP）、语音（WAV/MP3/M4A/WebM/OGG）与 PDF')

    req_key = ''
    if isinstance(request_key, str) and request_key.strip():
        req_key = request_key.strip()[:80]

    cfg.ensure_dirs()
    ident = secrets.token_hex(16)
    now = dt.datetime.now(TZ).isoformat(timespec='seconds')

    with tx(cfg.db_path, immediate=True) as conn:
        ensure_schema(conn)
        if req_key:
            prev = conn.execute('SELECT * FROM uploads WHERE request_key=?', (req_key,)).fetchone()
            if prev is not None:
                return dict(
                    id=prev['id'], name=prev['name'], size=prev['size'],
                    mime=prev['mime'], url='/upload/' + prev['id'],
                )
        target = cfg.uploads_dir / ident
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            if target.exists():
                target.unlink()
            raise
        conn.execute(
            'INSERT INTO uploads (id, name, size, mime, created, request_key) VALUES (?,?,?,?,?,?)',
            (ident, clean, len(raw), mime, now, req_key or None),
        )

    return dict(id=ident, name=clean, size=len(raw), mime=mime, url='/upload/' + ident)


def read_upload(cfg, upload_id):
    """Read upload metadata and bytes (strictly read-only, symlink-safe)."""
    if not isinstance(upload_id, str) or not HEX32.fullmatch(upload_id):
        raise StorageError('文件编号不正确', 400)
    conn = open_read_only(cfg.db_path)
    if conn is None:
        raise StorageError('文件不存在', 404, 'not_found')
    try:
        row = conn.execute('SELECT * FROM uploads WHERE id=?', (upload_id,)).fetchone()
        if row is None:
            raise StorageError('文件不存在', 404, 'not_found')
        info = dict(row)
    finally:
        conn.close()

    path = cfg.uploads_dir / upload_id
    if path.is_symlink() or not path.is_file():
        raise StorageError('原件文件不可读取', 404, 'not_found')
    raw = path.read_bytes()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise StorageError('原件体积超出上限', 413)
    return info, raw


def list_uploads_map(conn, ids):
    """Return {id: metadata_dict} for given upload IDs (0-DDL safe)."""
    valid = [i for i in (ids or []) if isinstance(i, str) and HEX32.fullmatch(i)]
    if not valid:
        return {}
    ph = ','.join('?' for _ in valid)
    rows = conn.execute(f'SELECT id, name, size, mime, created FROM uploads WHERE id IN ({ph})', valid).fetchall()
    return {
        r['id']: dict(id=r['id'], name=r['name'], size=r['size'], mime=r['mime'], url='/upload/' + r['id'])
        for r in rows
    }
