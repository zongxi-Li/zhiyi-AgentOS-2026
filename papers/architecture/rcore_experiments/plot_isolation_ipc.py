"""Verify independent file authorization and IPC runs, then generate plots and CSVs."""
import csv
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import ListedColormap


ROOT = Path(__file__).resolve().parent
COUNTS = (1, 4, 8, 16)
METHODS = (
    (0, "10 ms 轮询", "#6D5499", "D"),
    (1, "50 ms 轮询", "#315F91", "o"),
    (2, "内核消息唤醒", "#0D8175", "s"),
)
ROUND = ("n", "trial", "method")
AGENT = (*ROUND, "worker")
MESSAGE = (*AGENT, "pulse")


def log(name, marker):
    raw = (ROOT / f"isolation-ipc-{name}.log").read_text(encoding="utf-8", errors="replace")
    assert marker in raw and "exit=0 domain_release=0" in raw
    return raw


def records(raw, marker):
    return [{key: int(value) for key, value in (field.split("=", 1) for field in line.split()[1:])}
            for line in raw.splitlines() if line.startswith(marker + " ")]


def index(rows, keys):
    result = {tuple(row[key] for key in keys): row for row in rows}
    assert len(result) == len(rows)
    return result


def save_csv(name, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def capability_results(raw=None):
    if raw is None:
        raw = log("lease", "CAP_MATRIX_PASS trials=12")
    owners = index(records(raw, "CAP_OWNER"), ("handle",))
    workers = index(records(raw, "CAP_WORKER"), ("handle",))
    assert owners.keys() == workers.keys()
    assert {row["trial"] for row in owners.values()} == set(range(12))
    assert len({row["domain"] for row in owners.values()}) == len(owners)
    result = []
    for key, owner in sorted(owners.items(), key=lambda entry: entry[1]["trial"]):
        worker = workers[key]
        assert owner["revoke"] == int(owner["trial"] % 2 == 0)
        assert owner["unchanged"] == 1 and owner["reads"] == worker["reads"] == 256
        assert tuple(worker[key] for key in ("before", "live", "no_handle", "wrong_file", "write")) == (
            -13, 0, -13, -13, -13)
        assert worker["terminal"] == (-125 if owner["revoke"] else -110)
        if owner["revoke"]:
            assert owner["action_ms"] < worker["expires"]
            assert worker["observed_ms"] < worker["expires"]
        else:
            assert worker["observed_ms"] >= worker["expires"]
        result.append({**owner, **worker, "owner_us": owner["owner_ms"] * 1000 / owner["reads"],
                       "granted_us": worker["granted_ms"] * 1000 / worker["reads"]})
    return result


def ipc_results(raw=None, methods=METHODS):
    if raw is None:
        raw = log("monitor", "IPC_MATRIX_PASS rounds=72")
    tx = index(records(raw, "IPC_TX"), MESSAGE)
    rx = index(records(raw, "IPC_RX"), MESSAGE)
    agents = index(records(raw, "IPC_AGENT"), AGENT)
    rounds = index(records(raw, "IPC_ROUND"), ROUND)
    expected_rounds = {(n, trial, method) for n in COUNTS for trial in range(6) for method, *_ in methods}
    expected_agents = {(*key, worker) for key in expected_rounds for worker in range(key[0])}
    expected_messages = {(*key, pulse) for key in expected_agents for pulse in range(1, 4)}
    assert rounds.keys() == expected_rounds and agents.keys() == expected_agents
    assert tx.keys() == rx.keys() == expected_messages
    received, metrics = [], []
    for key, row in sorted(rx.items()):
        latency = row["received"] - tx[key]["sent"]
        assert latency >= 0
        if row["method"] == 2:
            assert row["empty"] == 0
        received.append({**row, "sent": tx[key]["sent"], "latency_ms": latency})
    for key, row in sorted(rounds.items()):
        n = row["n"]
        assert row["verified"] == n * 3
        messages = [rx[(*key, worker, pulse)] for worker in range(n) for pulse in range(1, 4)]
        dispatches = sum(agents[(*key, worker)]["dispatches"] for worker in range(n))
        metrics.append({**row, "dispatches": dispatches, "empty": sum(m["empty"] for m in messages),
                        "dropped": sum(m["dropped"] for m in messages)})
    return received, metrics


def summarize_ipc(messages, rounds):
    summary = []
    for n in COUNTS:
        for method in sorted({row["method"] for row in rounds}):
            def matches(row):
                return row["n"] == n and row["method"] == method

            cell = [row for row in rounds if matches(row)]
            latencies = sorted(row["latency_ms"] for row in messages if matches(row))
            count = sum(row["verified"] for row in cell)
            assert len(cell) == 6 and count == len(latencies)
            summary.append(dict(n=n, method=method, received=count, latency_p50_ms=median(latencies),
                latency_p95_ms=latencies[math.ceil(count * .95) - 1],
                median_dispatches_per_message=median(r["dispatches"] / r["verified"] for r in cell),
                median_empty_per_message=median(r["empty"] / r["verified"] for r in cell),
                dropped=sum(row["dropped"] for row in cell)))
    return summary


def save_figure(fig, name):
    for ext in ("png", "svg"):
        fig.savefig(ROOT / f"{name}.{ext}", dpi=180, facecolor="white")
    plt.close(fig)


def plot_capability(rows):
    fig, (status, latency) = plt.subplots(1, 2, figsize=(11, 4.45), layout="constrained",
                                         gridspec_kw={"width_ratios": [1.3, 1]})
    predicates = (("before", "授权前读目标"), ("live", "有效句柄读目标"), ("no_handle", "不带句柄读目标"),
                  ("wrong_file", "持句柄读其他文件"), ("write", "持只读句柄写目标"), ("terminal", "撤销或到期后读目标"))
    matrix = [[next(row[col] for row in rows if row["revoke"] == revoke)
               for col, _ in predicates] for revoke in (1, 0)]
    status.imshow([[int(value == 0) for value in row] for row in matrix], aspect="auto",
                  cmap=ListedColormap(["#F5DADF", "#CCE9E4"]), vmin=0, vmax=1)
    status.set(xticks=range(len(predicates)), xticklabels=[label for _, label in predicates],
               yticks=[0, 1], yticklabels=["撤销组（6 轮）", "到期组（6 轮）"], title="文件权限验收矩阵")
    plt.setp(status.get_xticklabels(), rotation=31, ha="right", rotation_mode="anchor")
    status.grid(False)
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            status.text(j, i, "允许" if value == 0 else f"{value}", ha="center", va="center")
    for row in rows:
        latency.plot([0, 1], [row["owner_us"], row["granted_us"]], "o-", color="#3D6488", alpha=.28)
    medians = [median(row[k] for row in rows) for k in ("owner_us", "granted_us")]
    latency.plot([0, 1], medians, "s-", color="#0D8175", label="中位数", lw=2.4)
    latency.set(xticks=[0, 1], xticklabels=["所有者直接读", "Worker 持授权读"],
                xlim=(-.2, 1.2), ylabel="微秒 / 读取", title="同一文件读取成本（12 对）")
    latency.legend(frameon=False)
    fig.suptitle("文件 Capability · 资源范围、只读权限与租约", fontsize=15, fontweight="bold")
    save_figure(fig, "13_文件Capability独立实验")


def plot_ipc(summary):
    fig, axes = plt.subplots(1, 3, figsize=(12.6, 4.2), layout="constrained")
    for method, label, color, marker in METHODS:
        rows = [row for row in summary if row["method"] == method]
        for ax, field in zip(axes, ("median_empty_per_message", "median_dispatches_per_message", "latency_p95_ms")):
            ax.plot(COUNTS, [row[field] for row in rows], color=color, marker=marker, label=label, lw=1.8)
    labels = ("空查次数 / 消息", "接收 Agent 调度次数 / 消息", "发送到接收 P95（ms）")
    for ax, label in zip(axes, labels):
        ax.set(xticks=COUNTS, xlabel="接收 Agent 数", ylabel=label)
    axes[0].legend(frameon=False, fontsize=9)
    fig.suptitle("Guest IPC 三组对照 · 每组每档 6 轮", fontsize=15, fontweight="bold")
    save_figure(fig, "14_Guest_IPC独立实验")


if __name__ == "__main__":
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams.update({"svg.fonttype": "path", "axes.spines.top": False, "axes.spines.right": False,
                         "axes.axisbelow": True, "axes.grid": True, "grid.alpha": .2})
    capability = capability_results()
    messages, rounds = ipc_results()
    summary = summarize_ipc(messages, rounds)
    save_csv("文件Capability逐轮数据.csv", capability)
    save_csv("Guest_IPC逐消息数据.csv", messages)
    save_csv("Guest_IPC逐轮数据.csv", rounds)
    save_csv("Guest_IPC汇总.csv", summary)
    plot_capability(capability)
    plot_ipc(summary)
    print(f"Validated {len(capability)} isolated Workers and {len(messages)} IPC messages in {len(rounds)} rounds")
    print({key: median(row[key] for row in capability) for key in ("owner_us", "granted_us")})
    for row in summary:
        if row["n"] == 16:
            print(row)
