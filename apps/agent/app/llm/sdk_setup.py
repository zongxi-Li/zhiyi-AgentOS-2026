"""Apply this service's SDK tracing policy before the first model request."""
import importlib
from agents.tracing import set_trace_provider
from agents.tracing.provider import DefaultTraceProvider
from agents.tracing import setup


def configure_sdk_tracing():
    # The pinned SDK otherwise constructs its default exporter even for
    # RunConfig(tracing_disabled=True). Preserve an explicitly installed provider.
    if setup.GLOBAL_TRACE_PROVIDER is None:
        provider = DefaultTraceProvider()
        provider.set_disabled(True)
        set_trace_provider(provider)


def warmup_sdk_definitions():
    # OpenAI lazily imports its resource/schema definitions on the first call.
    # Import definitions only: no request, client, API key or conversation state.
    importlib.import_module('openai.resources.chat.completions')
