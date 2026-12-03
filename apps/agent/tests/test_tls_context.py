import ssl
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.llm import tls_context


def test_verified_context_reuses_trust_only_and_honors_certificate_changes(tmp_path, monkeypatch):
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        assert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED
        return context
    monkeypatch.setattr(httpx,'create_ssl_context',create)
    monkeypatch.delenv('SSL_CERT_FILE',raising=False)
    monkeypatch.delenv('SSL_CERT_DIR',raising=False)
    tls_context._verified_context.cache_clear()
    try:
        first=tls_context.verified_context()
        assert tls_context.verified_context() is first and len(calls)==1
        certificate=tmp_path/'ca.pem'; certificate.write_text('first fixture')
        monkeypatch.setenv('SSL_CERT_FILE',str(certificate))
        second=tls_context.verified_context()
        assert second is not first and calls[-1]=={'verify':True,'trust_env':True}
        certificate.write_text('updated fixture with different trust')
        assert tls_context.verified_context() is not second
        isolated=tls_context.verified_context(False)
        monkeypatch.setenv('SSL_CERT_FILE',str(tmp_path/'other.pem'))
        assert tls_context.verified_context(False) is isolated
    finally:
        tls_context._verified_context.cache_clear()


def test_certificate_cache_uses_store_changes_instead_of_time(tmp_path, monkeypatch):
    bundle = tmp_path / 'default.pem'
    bundle.write_text('default CA')
    directory = tmp_path / 'certs'
    directory.mkdir()
    certificate = directory / 'root.pem'
    certificate.write_text('root CA')
    monkeypatch.setattr(tls_context.certifi, 'where', lambda: str(bundle))
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    monkeypatch.setattr(httpx, 'create_ssl_context', lambda **kwargs: object())
    tls_context._verified_context.cache_clear()
    try:
        first = tls_context.verified_context()
        monkeypatch.setattr(time, 'monotonic', lambda: 900000)
        assert tls_context.verified_context() is first
        bundle.write_text('rotated default CA')
        assert tls_context.verified_context() is not first
        monkeypatch.setenv('SSL_CERT_DIR', str(directory))
        custom = tls_context.verified_context()
        certificate.write_text('rotated directory CA')
        assert tls_context.verified_context() is not custom
    finally:
        tls_context._verified_context.cache_clear()


def test_concurrent_cold_clients_share_one_trust_context(monkeypatch):
    calls = []

    def create(**kwargs):
        time.sleep(.02)
        context = object()
        calls.append(context)
        return context

    monkeypatch.setattr(httpx, 'create_ssl_context', create)
    tls_context._verified_context.cache_clear()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            contexts = list(pool.map(lambda _: tls_context.verified_context(), range(8)))
        assert len(calls) == 1
        assert all(context is calls[0] for context in contexts)
    finally:
        tls_context._verified_context.cache_clear()
