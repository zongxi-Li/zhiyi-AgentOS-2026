"""Validate the calibrated Capability test and the blocking IPC baselines."""
from pathlib import Path
from statistics import median

from plot_isolation_ipc import (
    ROOT, COUNTS, METHODS, capability_results, font_manager, ipc_results, plt, records, save_csv,
    save_figure, summarize_ipc,
)


STRATEGIES = (*METHODS, (3, "原生让出式管道", "#B26730", "^"),
              (4, "等待队列管道", "#AB465F", "v"))


def load(mode, marker):
    raw = (ROOT / f"strong-{mode}.log").read_text(encoding="utf-8", errors="replace")
    assert marker in raw and "exit=0 domain_release=0" in raw
    return raw


def capability_plot(raw):
    samples = records(raw, "CAP_SAME")
    assert len(samples) == 12 and {row["trial"] for row in samples} == set(range(12))
    assert len(capability_results(raw)) == 12
    ranking = ("direct_us", "capability_us")
    for row in samples:
        assert row["reads"] == 1024
        for method in ("direct", "capability"):
            row[f"{method}_us"] = row[f"{method}_ms"] * 1000 / row["reads"]
        row["difference_us"] = row["capability_us"] - row["direct_us"]
    save_csv("文件Capability同进程配对数据.csv", samples)
    fig, (ax, delta) = plt.subplots(1, 2, figsize=(9, 4.2), layout="constrained")
    for row in samples:
        ax.plot([0, 1], [row[k] for k in ranking], "o-", color="#315F91", alpha=.32)
    centers = [median(row[k] for row in samples) for k in ranking]
    ax.plot([0, 1], centers, "s-", color="#087F74", lw=2.5, label="中位数")
    ax.set(xticks=[0, 1], xticklabels=["直接读取", "持只读句柄读取"], xlim=(-.2, 1.25), ylabel="微秒 / 次读取")
    ax.legend(frameon=False)
    delta.axhline(0, color="#555B65", lw=1)
    delta.scatter([row["trial"] + 1 for row in samples], [row["difference_us"] for row in samples], color="#087F74")
    delta.set(xticks=[1, 3, 5, 7, 9, 11, 12], xlabel="配对轮次", ylabel="持句柄读 − 直接读（微秒 / 次）")
    fig.suptitle("文件 Capability 开销 · 同一 Agent、同一文件", fontsize=14, fontweight="bold")
    save_figure(fig, "15_文件Capability同进程开销")
    print("Capability medians", *centers, "paired delta", median(r["difference_us"] for r in samples))


def ipc_plot(raw):
    messages, rounds = ipc_results(raw, STRATEGIES)
    summary = summarize_ipc(messages, rounds)
    save_csv("Guest_IPC强基线逐消息数据.csv", messages)
    save_csv("Guest_IPC强基线逐轮数据.csv", rounds)
    save_csv("Guest_IPC强基线汇总.csv", summary)
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), layout="constrained")
    for method, label, color, marker in STRATEGIES:
        rows = [row for row in summary if row["method"] == method]
        for ax, metric in zip(axes, ("median_dispatches_per_message", "latency_p95_ms")):
            values = [row[metric] for row in rows]
            ax.plot(COUNTS, values, label=label, color=color, marker=marker,
                    lw=2 if method in (2, 4) else 1.35, linestyle="-" if method in (2, 4) else "--")
    axes[0].set(yscale="log", ylabel="接收 Agent 调度次数 / 消息（对数轴）")
    axes[1].set(ylabel="发送到接收 P95（ms）")
    for ax in axes:
        ax.set(xticks=COUNTS, xlabel="接收 Agent 数")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncols=3, frameon=False, fontsize=9)
    fig.suptitle("Guest IPC · 与两种管道等待机制对照", fontsize=14, fontweight="bold")
    save_figure(fig, "16_Guest_IPC与管道强基线")
    print(f"IPC verified {len(messages)} of {len(messages)} messages in {len(rounds)} rounds")
    for row in summary:
        if row["n"] == 16:
            print(row)


if __name__ == "__main__":
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "axes.axisbelow": True, "grid.alpha": .23, "svg.fonttype": "path"})
    capability_plot(load("lease", "CAP_MATRIX_PASS trials=12"))
    ipc_plot(load("monitor", "IPC_MATRIX_PASS rounds=120"))
