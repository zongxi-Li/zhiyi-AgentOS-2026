"""服务端模型供应商档案管理 API：查询 / 热切换 / 新增 / 删除 / 连通性测试。

切换只影响新请求（chat 每请求解析配置、执行链路 gateway 按 refresh 重建），
在途请求继续使用原供应商，无需重启容器。
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import contextmanager
from copy import deepcopy
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.llm.profiles import (
    KEY_SOURCE_MISSING,
    ProviderProfile,
    get_profile_store,
)
from app.llm.capabilities import provider_family
from app.llm.gateway import get_llm_gateway

router = APIRouter()
logger = logging.getLogger(__name__)

_ALLOWED_PROVIDERS = {"deepseek", "glm", "qwen", "openai-compatible"}


@contextmanager
def _profile_update(http_request: Request, *, force: bool = False):
    """Commit profile, gateway and ACG changes in one non-awaiting request section."""
    store = get_profile_store()
    previous = deepcopy(store.load())

    def active_config(data):
        active = str(data.get("active") or "").lower()
        return next((p for p in data.get("profiles", []) if p["name"].lower() == active), None)

    try:
        yield
        if force or active_config(previous) != active_config(store.load()):
            gateway = get_llm_gateway(refresh=True)
            synchronize = getattr(http_request.app.state, "sync_llm_profile", None)
            if synchronize is not None:
                synchronize(gateway.config)
    except BaseException as exc:
        store.save(previous)
        get_llm_gateway(refresh=True)
        if isinstance(exc, (HTTPException, KeyError)) or not isinstance(exc, Exception):
            raise
        logger.error("Model profile synchronization failed. type=%s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="模型配置同步失败，已保留原供应商配置") from None


class SwitchActiveRequest(BaseModel):
    name: str


class UpsertProfileRequest(BaseModel):
    name: str
    provider: str = "openai-compatible"
    base_url: str
    model: str
    api_key: str = ""
    api_key_env: str = ""


class TestProfileRequest(BaseModel):
    name: str


class ProbeProfileRequest(BaseModel):
    """草稿态连接参数：填了地址/密钥但尚未保存的新增供应商表单。"""
    base_url: str
    api_key: str = ""
    api_key_env: str = ""


class VerifyModelRequest(BaseModel):
    """草稿态单模型验证参数：对选中的模型发起一次最小真实生成。"""
    base_url: str
    model: str
    api_key: str = ""
    api_key_env: str = ""


# 聚合网关目录里的非对话条目类型；出现即从候选中剔除（type 字段缺失的条目保留）。
_NON_CHAT_MODEL_TYPES = frozenset({"embedding", "image", "video", "transcription", "speech", "decision"})


def _model_entry_type(item: Any) -> str:
    # openai SDK Model 走 extra="allow"：未知 JSON 字段同时落在属性与 model_extra；
    # 简单对象（测试桩）只有其一。两种形态都认，取不到视为无类型信息。
    extra = getattr(item, "model_extra", None) or {}
    return str(extra.get("type") or getattr(item, "type", "") or "").strip().lower()


def _model_go_metadata(item: Any) -> bool:
    """OpenCode 目录约定：Go 订阅内模型带 go 元数据（monthly_usage 等）。

    无此字段的网关（DeepSeek/GLM 官方等）返回 False，前端不分组、行为不变。
    """
    extra = getattr(item, "model_extra", None) or {}
    value = extra.get("go", None)
    if value is None:
        value = getattr(item, "go", None)
    return isinstance(value, dict) and bool(value)


def _store_payload() -> Dict[str, Any]:
    store = get_profile_store()
    active = store.active_name()
    profiles: List[Dict[str, Any]] = []
    for profile in store.list_profiles():
        profiles.append(profile.to_public_dict(active=profile.name.lower() == active.lower()))
    return {
        "active": active,
        "profiles": profiles,
        "source": "profile" if any(p["active"] and p["usable"] for p in profiles) else "env",
    }


@router.get("/llm/profiles")
async def list_llm_profiles():
    """列出服务端供应商档案与当前激活项（不含任何密钥）。"""
    return _store_payload()


@router.get("/llm/provider-models")
async def list_provider_models():
    """Read model IDs from each configured provider connection."""
    from openai import AsyncOpenAI
    from app.llm.capabilities import normalize_deepseek_model

    store = get_profile_store()
    profiles = store.list_profiles()
    connections = {
        (profile.provider, profile.base_url.rstrip("/"), profile.resolved_api_key())
        for profile in profiles if profile.is_usable()
    }
    # The effective system connection can come from environment configuration.
    gateway = get_llm_gateway()
    config = gateway.config
    if config.provider not in {"", "mock", "unavailable"} and config.base_url and config.api_key:
        connections.add((config.provider, config.base_url.rstrip("/"), config.api_key))

    async def discover(provider, base_url, api_key):
        try:
            async with AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=8.0, max_retries=0) as client:
                page = await client.models.list()
            models = sorted({
                normalize_deepseek_model(item.id) if provider == "deepseek" else item.id
                for item in page.data if getattr(item, "id", "")
            })
            return {"provider": provider, "models": models, "status": "loaded"}
        except Exception as exc:
            logger.info("Provider model listing failed for %s (%s)", provider, type(exc).__name__)
            return {"provider": provider, "models": [], "status": "unavailable"}

    return {"catalogs": await asyncio.gather(*(discover(*connection) for connection in sorted(connections)))}


@router.post("/llm/profiles/active")
async def switch_llm_profile(request: SwitchActiveRequest, http_request: Request):
    """热切换激活供应商：写档案并重建执行链路 gateway，新请求立即生效。"""
    store = get_profile_store()
    with _profile_update(http_request, force=True):
        try:
            profile = store.set_active(request.name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not profile.is_usable():
            raise HTTPException(
                status_code=400,
                detail=f"供应商 {profile.name} 缺少可用的 API Key 或模型配置，无法激活",
            )
    logger.info("LLM provider switched to %s (%s/%s)", profile.name, profile.provider, profile.model)
    return _store_payload()


@router.post("/llm/profiles")
async def upsert_llm_profile(request: UpsertProfileRequest, http_request: Request):
    """新增或更新供应商档案；密钥只落本地数据卷，响应中永不回显。"""
    name = request.name.strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="供应商名称不能为空且不超过 64 字符")
    provider = request.provider.strip().lower()
    if provider not in _ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"provider 仅支持：{'、'.join(sorted(_ALLOWED_PROVIDERS))}",
        )
    base_url = request.base_url.strip()
    if not base_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="API 地址必须是 http:// 或 https:// 开头")
    if "@" in base_url:
        raise HTTPException(status_code=400, detail="API 地址不能包含用户名或密码")
    model = request.model.strip()
    if not model:
        raise HTTPException(status_code=400, detail="模型名称不能为空")
    profile = ProviderProfile(
        name=name,
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=request.api_key.strip(),
        api_key_env=request.api_key_env.strip(),
    )
    if profile.key_source == KEY_SOURCE_MISSING:
        raise HTTPException(
            status_code=400,
            detail="未提供 API Key：请填写 api_key，或指定 api_key_env 引用服务端已有密钥变量",
        )
    with _profile_update(http_request):
        get_profile_store().upsert(profile)
    return _store_payload()


@router.delete("/llm/profiles/{name}")
async def delete_llm_profile(name: str, http_request: Request):
    store = get_profile_store()
    with _profile_update(http_request):
        try:
            store.delete(name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _store_payload()


@router.post("/llm/profiles/test")
async def test_llm_profile(request: TestProfileRequest):
    """对指定档案发起一次轻量连通性探测（GET /models，10s 超时）。"""
    store = get_profile_store()
    matched = next(
        (p for p in store.list_profiles() if p.name.lower() == request.name.strip().lower()),
        None,
    )
    if matched is None:
        raise HTTPException(status_code=404, detail=f"供应商档案不存在: {request.name}")
    if not matched.is_usable():
        return {"ok": False, "error": "缺少可用的 API Key 或模型配置", "latency_ms": None}
    from openai import AsyncOpenAI

    started = time.perf_counter()
    client = AsyncOpenAI(
        api_key=matched.resolved_api_key(),
        base_url=matched.base_url.rstrip("/"),
        timeout=10.0,
    )
    try:
        page = await client.models.list()
        models = sorted({item.id for item in page.data if getattr(item, "id", "")})[:20]
        return {"ok": True, "models": models, "latency_ms": int((time.perf_counter() - started) * 1000)}
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc)[:300] or type(exc).__name__,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    finally:
        await client.close()


@router.post("/llm/profiles/probe")
async def probe_llm_profile(request: ProbeProfileRequest):
    """按草稿连接参数探测模型清单与建议类型；不落盘、不切换、不触碰档案库。"""
    base_url, api_key = _resolve_draft_connection(
        request.base_url.strip(), request.api_key, request.api_key_env,
    )
    # 建议类型只认官方域名，不用模型名兜底——第三方网关即使代理 glm/deepseek
    # 等模型，也必须按 openai-compatible 标准合同对话，避免厂商私有参数误命中。
    suggestion = provider_family(base_url=base_url) or "openai-compatible"

    from openai import AsyncOpenAI

    started = time.perf_counter()
    try:
        async with AsyncOpenAI(api_key=api_key, base_url=base_url.rstrip("/"), timeout=10.0) as client:
            page = await client.models.list()
        entries = [item for item in page.data if getattr(item, "id", "")]
        # 聚合网关（如 opencode.ai）返回全量目录且无权限元数据；非对话条目
        # （embedding/video 等）不能用于 chat.completions，按 type 剔除。带
        # type 的目录只保留对话模型；无 type 的目录保持全量（不臆造过滤依据）。
        chats = [item for item in entries if _model_entry_type(item) not in _NON_CHAT_MODEL_TYPES]
        models = sorted({item.id for item in chats})[:200]
        # Go 订阅内模型带 go 元数据；余额计费模型无此字段，误选会 402。
        go_covered = sorted({item.id for item in chats if _model_go_metadata(item) and item.id in set(models)})
        return {
            "ok": True, "models": models, "go_covered": go_covered,
            "total_detected": len(entries),
            "provider_suggestion": suggestion,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        # 探测失败是可用信息（如端点不实现 GET /models），不是服务端错误：
        # 上浮错误文本，让前端回落到手动填写模型。
        return {
            "ok": False, "models": [], "go_covered": [], "total_detected": 0,
            "provider_suggestion": suggestion,
            "error": str(exc)[:300] or type(exc).__name__,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }


def _resolve_draft_connection(base_url: str, api_key: str, api_key_env: str) -> tuple[str, str]:
    """校验草稿地址并解析密钥（inline 或 api_key_env 含 *_FILE），返回 (base_url, api_key)。"""
    if not base_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="API 地址必须是 http:// 或 https:// 开头")
    if "@" in base_url:
        raise HTTPException(status_code=400, detail="API 地址不能包含用户名或密码")
    # 密钥解析与已保存档案同一语义：api_key_env（含 *_FILE）优先，回落 inline。
    draft = ProviderProfile(
        name="probe", provider="openai-compatible", base_url=base_url, model="probe",
        api_key=api_key.strip(), api_key_env=api_key_env.strip(),
    )
    api_key = draft.resolved_api_key()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="未提供 API Key：请填写 api_key，或指定 api_key_env 引用服务端已有密钥变量",
        )
    return base_url, api_key


@router.post("/llm/profiles/verify-model")
async def verify_llm_profile_model(request: VerifyModelRequest):
    """对草稿选中的模型发一次最小真实生成，验证 key 对该模型的实际可用性。

    目录接口没有权限元数据，"能不能用"只有真实调用才能回答；验证走知弈
    生产适配层（同一套 per-model 参数适配），错误原文上浮供前端提示。
    """
    base_url, api_key = _resolve_draft_connection(
        request.base_url.strip(), request.api_key, request.api_key_env,
    )
    model = request.model.strip()
    if not model:
        raise HTTPException(status_code=400, detail="模型名称不能为空")

    from app.llm.providers.openai_compatible_provider import LLMProviderError, OpenAICompatibleProvider

    started = time.perf_counter()
    try:
        provider = OpenAICompatibleProvider(
            base_url=base_url, api_key=api_key, model=model, timeout_seconds=60.0,
        )
        # 适配层是同步 SDK；放线程池执行，绝不阻塞事件循环（否则对同进程
        # 端点自检会自锁死，对远端验证期间全服务请求冻结）。
        await asyncio.to_thread(provider.generate_text, "Reply with a single word: OK", max_tokens=64)
    except LLMProviderError as exc:
        return {
            "ok": False, "error": str(exc)[:300],
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False, "error": str(exc)[:300] or type(exc).__name__,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    return {"ok": True, "latency_ms": int((time.perf_counter() - started) * 1000)}


__all__ = ["router"]
