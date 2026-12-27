"""供应商档案热切换：档案存储、双解析链路接入与管理 API。"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.llm.config import LLMConfig
from app.llm.gateway import set_llm_gateway_for_tests
from app.llm.profiles import (
    ProviderProfile,
    get_profile_store,
    resolve_active_profile,
    set_profile_store_for_tests,
)
from app.ai_engine.model_runtime import _resolve_system_provider_config

_SECRET_ENVS = (
    "GLM_API_KEY", "GLM_API_KEY_FILE",
    "DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY_FILE",
    "DASHSCOPE_API_KEY", "QWEN_API_KEY", "DASHSCOPE_API_KEY_FILE", "QWEN_API_KEY_FILE",
)
_LLM_ENVS = ("AGENTOS_LLM_PROVIDER", "AGENTOS_LLM_BASE_URL", "AGENTOS_LLM_API_KEY", "AGENTOS_LLM_MODEL")


@pytest.fixture
def profile_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTOS_LLM_PROFILES_FILE", str(tmp_path / "llm_profiles.json"))
    for name in _LLM_ENVS + _SECRET_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GLM_API_KEY", "key-glm")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "key-deepseek")
    monkeypatch.setenv("TEXT_ENGINE", "glm")
    monkeypatch.setenv("GLM_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4")
    monkeypatch.setenv("GLM_MODEL", "glm-5.3-flash")
    monkeypatch.delenv("QWEN_ENABLED", raising=False)
    set_profile_store_for_tests(None)
    yield monkeypatch
    set_profile_store_for_tests(None)
    set_llm_gateway_for_tests(None)


def test_bootstrap_seeds_from_env_and_keeps_env_behavior(profile_env):
    store = get_profile_store()
    data = store.load()
    names = {p.name for p in store.list_profiles()}
    assert {"glm", "glm-payg", "deepseek", "qwen"} <= names
    assert data["active"] == "glm"
    # 档案文件已落盘
    assert (store.path).exists()

    profile = resolve_active_profile()
    assert profile is not None and profile.name == "glm"
    assert profile.base_url == "https://open.bigmodel.cn/api/coding/paas/v4"

    config = LLMConfig.from_env()
    assert config.provider == "glm"
    assert config.model == "glm-5.3-flash"


def test_switch_rebuilds_resolution_for_both_paths(profile_env):
    store = get_profile_store()
    store.set_active("deepseek")

    config = LLMConfig.from_env()
    assert config.provider == "deepseek"
    assert config.api_key == "key-deepseek"

    provider, model, base_url, api_key = _resolve_system_provider_config()
    assert provider == "deepseek"
    assert api_key == "key-deepseek"
    assert base_url == "https://api.deepseek.com/v1"
    assert model  # 默认模型名存在即可，归一化逻辑单独测试覆盖


def test_switch_to_unusable_profile_falls_back_to_env(profile_env):
    store = get_profile_store()
    store.set_active("qwen")  # qwen 无 key，档案不可用

    assert resolve_active_profile() is None
    assert LLMConfig.from_env().provider == "glm"


def test_upsert_inline_profile_and_delete_active(profile_env, tmp_path):
    store = get_profile_store()
    store.upsert(ProviderProfile(
        name="自备端点",
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="demo-model",
        api_key="key-inline",
    ))
    store.set_active("自备端点")

    profile = resolve_active_profile()
    assert profile is not None and profile.provider == "openai-compatible"
    assert LLMConfig.from_env().base_url == "https://api.example.com/v1"

    store.delete("自备端点")
    assert store.active_name() == ""
    assert LLMConfig.from_env().provider == "glm"


def test_profile_api_roundtrip(profile_env):
    from app.api import llm_admin

    app = FastAPI()
    app.include_router(llm_admin.router)
    client = TestClient(app)

    listing = client.get("/llm/profiles").json()
    assert listing["active"] == "glm"
    assert listing["source"] == "profile"
    assert all("api_key" not in p and "api_key_env" not in p for p in listing["profiles"])

    switched = client.post("/llm/profiles/active", json={"name": "deepseek"})
    assert switched.status_code == 200
    assert switched.json()["active"] == "deepseek"

    assert client.post("/llm/profiles/active", json={"name": "nope"}).status_code == 404

    bad = client.post("/llm/profiles", json={
        "name": "bad", "provider": "openai-compatible",
        "base_url": "ftp://x/v1", "model": "m", "api_key": "k",
    })
    assert bad.status_code == 400

    created = client.post("/llm/profiles", json={
        "name": "relay", "provider": "openai-compatible",
        "base_url": "https://api.relay.example/v1", "model": "demo", "api_key": "k-relay",
    })
    assert created.status_code == 200
    assert any(p["name"] == "relay" and p["key_source"] == "inline" for p in created.json()["profiles"])

    assert client.post("/llm/profiles/test", json={"name": "nope"}).status_code == 404
    deleted = client.delete("/llm/profiles/relay")
    assert deleted.status_code == 200
    assert all(p["name"] != "relay" for p in deleted.json()["profiles"])


def test_probe_lists_draft_models_without_persisting(profile_env, monkeypatch):
    """草稿态探测：按填写的地址/密钥拉模型清单并建议类型，不落盘、不切换。"""
    from types import SimpleNamespace
    from app.api import llm_admin

    calls = []

    class Client:
        def __init__(self, *, api_key, base_url, **kwargs):
            calls.append((api_key, base_url))
            self.key = api_key
            self.models = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list(self):
            if self.key == "k-bad":
                raise RuntimeError("boom")
            ids = ["opus-4.1", "glm-5.3-flash", "opus-4.1"]
            return SimpleNamespace(data=[SimpleNamespace(id=name) for name in ids])

    monkeypatch.setattr("openai.AsyncOpenAI", Client)
    app = FastAPI()
    app.include_router(llm_admin.router)
    store = get_profile_store()
    before = [p.name for p in store.list_profiles()]

    with TestClient(app) as client:
        ok = client.post("/llm/profiles/probe", json={
            "base_url": "https://opencode.ai/zen/v1", "api_key": "k-opencode",
        })
        assert ok.status_code == 200
        body = ok.json()
        assert body["ok"] is True
        assert body["models"] == ["glm-5.3-flash", "opus-4.1"]
        # 第三方网关域名不在官方域名表 → 建议 openai-compatible
        assert body["provider_suggestion"] == "openai-compatible"
        assert calls[-1] == ("k-opencode", "https://opencode.ai/zen/v1")
        # 探测不落盘：档案集合与激活项都不变
        assert [p.name for p in store.list_profiles()] == before
        assert store.active_name() == "glm"

        # 官方域名建议对应族；api_key_env 走环境变量解析（profile_env 里有 key-glm）
        official = client.post("/llm/profiles/probe", json={
            "base_url": "https://open.bigmodel.cn/api/paas/v4", "api_key_env": "GLM_API_KEY",
        })
        assert official.status_code == 200
        assert official.json()["provider_suggestion"] == "glm"
        assert calls[-1] == ("key-glm", "https://open.bigmodel.cn/api/paas/v4")

        # 地址校验与缺密钥：400 且不发起网络请求
        assert client.post("/llm/profiles/probe", json={
            "base_url": "ftp://x/v1", "api_key": "k",
        }).status_code == 400
        assert client.post("/llm/profiles/probe", json={
            "base_url": "https://x/v1",
        }).status_code == 400
        assert len(calls) == 2

        # 端点探测失败（如不实现 GET /models）：200 + ok=False，错误文本上浮供前端回落手填
        failing = client.post("/llm/profiles/probe", json={
            "base_url": "https://x/v1", "api_key": "k-bad",
        })
        assert failing.status_code == 200
        failed = failing.json()
        assert failed["ok"] is False
        assert "boom" in failed["error"]
        assert failed["models"] == []


def test_probe_filters_non_chat_model_types(profile_env, monkeypatch):
    """聚合网关目录混有非对话模型（embedding/video 等）：按 type 字段剔除，未知 type 保持全量。"""
    from types import SimpleNamespace
    from app.api import llm_admin

    class Client:
        def __init__(self, *, api_key, base_url, **kwargs):
            self.models = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list(self):
            # type 走 SDK extra 字段（model_extra / 属性两种形态都真实存在）
            return SimpleNamespace(data=[
                SimpleNamespace(id="glm-5.3-flash", type="chat"),
                SimpleNamespace(id="mistral-embed", model_extra={"type": "embedding"}),
                SimpleNamespace(id="minimax-h3-video", type="video"),
                SimpleNamespace(id="some-decision-model", type="decision"),
                SimpleNamespace(id="legacy-untyped-model"),  # 无 type：视为对话保留
            ])

    monkeypatch.setattr("openai.AsyncOpenAI", Client)
    app = FastAPI()
    app.include_router(llm_admin.router)
    with TestClient(app) as client:
        body = client.post("/llm/profiles/probe", json={
            "base_url": "https://gateway.example/v1", "api_key": "k",
        }).json()
    assert body["ok"] is True
    assert body["models"] == ["glm-5.3-flash", "legacy-untyped-model"]
    assert body["total_detected"] == 5


def test_probe_marks_go_covered_models(profile_env, monkeypatch):
    """OpenCode 目录里 Go 订阅内模型带 go 元数据：返回 go_covered 供前端分组与自动选中。"""
    from types import SimpleNamespace
    from app.api import llm_admin

    class Client:
        def __init__(self, *, api_key, base_url, **kwargs):
            self.models = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list(self):
            # go 字段走 SDK extra（属性与 model_extra 两种形态都真实存在）
            return SimpleNamespace(data=[
                SimpleNamespace(id="glm-5.3-flash", type="chat", go={"monthly_usage": 100}),
                SimpleNamespace(id="claude-sonnet-5", type="chat", model_extra={"go": {"monthly_usage": 50}}),
                SimpleNamespace(id="amazon-ergo-1.0", type="chat"),  # 无 go：按量计费
                SimpleNamespace(id="go-embed", type="embedding", go={"monthly_usage": 1}),  # 非对话：即便有 go 也剔除
            ])

    monkeypatch.setattr("openai.AsyncOpenAI", Client)
    app = FastAPI()
    app.include_router(llm_admin.router)
    with TestClient(app) as client:
        body = client.post("/llm/profiles/probe", json={
            "base_url": "https://opencode.ai/zen/v1", "api_key": "k",
        }).json()
    assert body["ok"] is True
    assert body["models"] == ["amazon-ergo-1.0", "claude-sonnet-5", "glm-5.3-flash"]
    # go_covered 必是 models 的子集，且只含对话模型
    assert body["go_covered"] == ["claude-sonnet-5", "glm-5.3-flash"]
    assert set(body["go_covered"]) <= set(body["models"])


def test_verify_model_runs_a_real_minimal_completion(profile_env, monkeypatch):
    """草稿模型验证：按真实调用路径发一次最小生成，权限/参数错误原文上浮，不落盘。"""
    from types import SimpleNamespace
    from app.api import llm_admin

    calls = []

    class Completions:
        def create(self, **kwargs):
            calls.append(kwargs)
            if kwargs["model"] == "no-access":
                raise RuntimeError("Error code: 403 - model not available on your plan")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="OK"), finish_reason="stop")],
                usage=None, id="resp-1",
            )

    class SyncClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=Completions())

    monkeypatch.setattr("openai.OpenAI", SyncClient)
    app = FastAPI()
    app.include_router(llm_admin.router)
    store = get_profile_store()
    before = [p.name for p in store.list_profiles()]
    with TestClient(app) as client:
        ok = client.post("/llm/profiles/verify-model", json={
            "base_url": "https://gateway.example/v1", "api_key": "k", "model": "glm-5.3-flash",
        })
        assert ok.status_code == 200
        body = ok.json()
        assert body["ok"] is True
        assert calls[0]["model"] == "glm-5.3-flash"
        # 真实验证走知弈适配层：请求带最小输出预算而非无限生成
        assert calls[0]["max_tokens"] <= 128

        denied = client.post("/llm/profiles/verify-model", json={
            "base_url": "https://gateway.example/v1", "api_key": "k", "model": "no-access",
        })
        assert denied.status_code == 200
        failed = denied.json()
        assert failed["ok"] is False
        assert "403" in failed["error"]
        assert "plan" in failed["error"]

        # 地址校验与缺密钥：400 且不发起调用
        assert client.post("/llm/profiles/verify-model", json={
            "base_url": "ftp://x/v1", "api_key": "k", "model": "m",
        }).status_code == 400
        assert client.post("/llm/profiles/verify-model", json={
            "base_url": "https://x/v1", "model": "m",
        }).status_code == 400
        assert len(calls) == 2
        # 验证不落盘
        assert [p.name for p in store.list_profiles()] == before
        assert store.active_name() == "glm"


def test_model_catalog_reads_each_configured_connection_without_switching(profile_env, monkeypatch):
    from types import SimpleNamespace
    from app.api import llm_admin

    calls = []

    class Client:
        def __init__(self, *, api_key, base_url, **kwargs):
            self.key = api_key
            calls.append((api_key, base_url))
            self.models = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list(self):
            ids = ['deepseek-chat', 'deepseek-v4-pro'] if self.key == 'key-deepseek' else ['glm-5.3-flash', 'glm-example']
            return SimpleNamespace(data=[SimpleNamespace(id=name) for name in ids])

    monkeypatch.setattr('openai.AsyncOpenAI', Client)
    app = FastAPI()
    app.include_router(llm_admin.router)
    with TestClient(app) as client:
        response = client.get('/llm/provider-models')
    assert response.status_code == 200
    models = {entry['provider']: entry['models'] for entry in response.json()['catalogs']}
    assert models['deepseek'] == ['deepseek-flash', 'deepseek-v4-pro']
    assert models['glm'] == ['glm-5.3-flash', 'glm-example']
    assert {key for key, _ in calls} == {'key-deepseek', 'key-glm'}
    assert 'key-deepseek' not in response.text and 'key-glm' not in response.text
    assert get_profile_store().active_name() == 'glm'
