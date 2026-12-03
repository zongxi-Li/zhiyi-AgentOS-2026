"""Reuse immutable trust configuration, never per-run HTTP/stream state.

On Windows each httpx transport can reload the same certificate bundle. A
client with environment proxies may build four transports. Certificate checks,
hostname validation and environment CA overrides remain httpx defaults.
"""
from functools import lru_cache
import os
from pathlib import Path
import threading

import certifi
import httpx


def _stamp(path):
    if not path:
        return None
    try:
        stat = Path(path).stat()
        return (path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return (path, None, None)


def _directory_stamp(path):
    if not path:
        return None
    try:
        return (_stamp(path), tuple(sorted(
            _stamp(str(entry)) for entry in Path(path).iterdir() if entry.is_file()
        )))
    except OSError:
        return (_stamp(path), None)


@lru_cache(maxsize=8)
def _verified_context(trust_env, cert_file, cert_directory, default_bundle):
    # Never mutate this context after it is returned to any transport.
    return httpx.create_ssl_context(verify=True, trust_env=trust_env)


_context_lock = threading.Lock()


def verified_context(trust_env=True):
    cert_file = os.environ.get('SSL_CERT_FILE') if trust_env else None
    cert_directory = os.environ.get('SSL_CERT_DIR') if trust_env and not cert_file else None
    # Rebuild on trust-store changes, not elapsed time. Serialize cold builds
    # because lru_cache alone permits concurrent misses for the same key.
    with _context_lock:
        return _verified_context(trust_env, _stamp(cert_file),
            _directory_stamp(cert_directory),
            _stamp(certifi.where()) if not cert_file and not cert_directory else None)
