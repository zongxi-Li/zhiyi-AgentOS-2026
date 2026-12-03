import httpx
from agents import tracing
from agents.tracing import setup

from app.llm.sdk_setup import configure_sdk_tracing, warmup_sdk_definitions


def test_disabled_sdk_tracing_does_not_construct_export_http_client(monkeypatch):
    monkeypatch.setattr(setup, 'GLOBAL_TRACE_PROVIDER', None)

    def reject_client(*args, **kwargs):
        raise AssertionError('Disabled tracing constructed an export client')

    monkeypatch.setattr(httpx, 'Client', reject_client)
    configure_sdk_tracing()
    provider = setup.GLOBAL_TRACE_PROVIDER
    assert provider is not None
    with tracing.trace('disabled request', disabled=True):
        pass
    configure_sdk_tracing()
    assert setup.GLOBAL_TRACE_PROVIDER is provider


def test_explicit_sdk_tracing_provider_is_preserved(monkeypatch):
    provider = object()
    monkeypatch.setattr(setup, 'GLOBAL_TRACE_PROVIDER', provider)
    configure_sdk_tracing()
    assert setup.GLOBAL_TRACE_PROVIDER is provider


def test_sdk_definition_warmup_does_not_construct_http_clients(monkeypatch):
    def reject_client(*args, **kwargs):
        raise AssertionError('Definition warmup constructed an HTTP client')

    monkeypatch.setattr(httpx, 'Client', reject_client)
    monkeypatch.setattr(httpx, 'AsyncClient', reject_client)
    warmup_sdk_definitions()
