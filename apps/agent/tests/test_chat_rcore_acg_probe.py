from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import chat
from adapters.kernel.protocols import KernelAdapterError


class _ProbeProvider:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.calls = []

    async def execute(self, name, arguments):
        self.calls.append((name, arguments))
        value = next(self.frames)
        if isinstance(value, Exception):
            raise value
        return type("Result", (), {"output": value})()


def _client(monkeypatch, provider):
    monkeypatch.setattr(chat, "_guest_kernel_provider", lambda: provider)
    app = FastAPI()
    app.include_router(chat.router, prefix="/ai")
    return TestClient(app)


def _frame(pid=9, running=False, output=""):
    return {
        "boot_id": "0123456789abcdef",
        "session_id": "a" * 32,
        "pid": pid,
        "running": running,
        "exit_code": None if running else 0,
        "output": output,
    }


def test_p16_probe_collects_a_slow_guest_receipt_without_restarting(monkeypatch):
    receipt = "ACG_RUN_PROBE transfer=1 preempt=1 park=1 ok=1\n"
    provider = _ProbeProvider(
        [
            _frame(running=True),
            _frame(running=True, output="ACG_RUN_PROBE transfer=1 "),
            _frame(output="preempt=1 park=1 ok=1\n"),
        ]
    )

    with _client(monkeypatch, provider) as client:
        response = client.post("/ai/chat/guest-lab/acg-probe", json={})

    assert response.status_code == 200
    assert response.json() == {
        "boot_id": "0123456789abcdef",
        "pid": 9,
        "exit_code": 0,
        "output": receipt,
    }
    assert provider.calls == [
        ("kernel.shell.run", {"command": "acg_demo probe ka"}),
        ("kernel.shell.poll", {"pid": 9}),
        ("kernel.shell.poll", {"pid": 9}),
    ]


def test_p16_probe_drops_a_receipt_if_the_guest_reboots(monkeypatch):
    provider = _ProbeProvider(
        [
            _frame(running=True),
            {**_frame(), "boot_id": "fedcba9876543210"},
        ]
    )

    with _client(monkeypatch, provider) as client:
        response = client.post("/ai/chat/guest-lab/acg-probe", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "GUEST_SHELL_SESSION_CHANGED"
    assert len(provider.calls) == 2


def test_p16_probe_does_not_retry_an_unknown_guest_outcome(monkeypatch):
    provider = _ProbeProvider(
        [
            KernelAdapterError("OUTCOME_UNKNOWN", "outcome unknown", retryable=True),
        ]
    )

    with _client(monkeypatch, provider) as client:
        response = client.post("/ai/chat/guest-lab/acg-probe", json={})

    assert response.status_code == 409
    assert "未自动重发" in response.json()["detail"]["message"]
    assert provider.calls == [("kernel.shell.run", {"command": "acg_demo probe ka"})]


def test_p16_probe_explains_guest_startup_timeout(monkeypatch):
    provider = _ProbeProvider(
        [KernelAdapterError("KERNEL_TIMEOUT", "serial timeout", retryable=True)]
    )

    with _client(monkeypatch, provider) as client:
        response = client.post("/ai/chat/guest-lab/acg-probe", json={})

    assert response.status_code == 504
    assert "P16 QEMU" in response.json()["detail"]["message"]
    assert provider.calls == [("kernel.shell.run", {"command": "acg_demo probe ka"})]


def test_p16_probe_rejects_additional_input(monkeypatch):
    provider = _ProbeProvider([])

    with _client(monkeypatch, provider) as client:
        response = client.post(
            "/ai/chat/guest-lab/acg-probe", json={"command": "other"}
        )

    assert response.status_code == 422
    assert provider.calls == []
