"""Verify the contest experiment logs and render Context Path comparisons."""
import csv
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager


ROOT = Path(__file__).resolve().parent
DEPTHS = (8, 32, 64, 128)
METHODS = ("按序号逐节点查询", "每次取快照＋逐节点版本校验", "每次取快照＋直接读取映射")


def records(raw, tag):
    return [dict(field.split("=", 1) for field in line.split()[1:])
            for line in raw.splitlines() if line.startswith(tag + " ")]


def save_csv(name, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def context_rows():
    raw = (ROOT / "contest-context.log").read_text(encoding="utf-8", errors="replace")
    assert "PATH_BENCH_PASS exit=0 domain_release=0" in raw
    rows = [{key: int(value) for key, value in row.items()} for row in records(raw, "PATH_BENCH")]
    expected = {(nodes, trial, method) for nodes in DEPTHS for trial in range(6) for method in range(3)}
    assert len(rows) == len(expected)
    assert {(row["nodes"], row["trial"], row["method"]) for row in rows} == expected
    for row in rows:
        assert row["reads"] == 32768 and row["elapsed_ms"] > 0
        # Sequence lookup checks the matching slot version via a second context query.
        method, reads = row["method"], row["reads"]
        passes = reads // row["nodes"]
        row["query_calls_measured_loop"] = (2 * reads, reads + passes, passes)[method]
        row["us_per_node"] = row["elapsed_ms"] * 1000 / reads
    for nodes in DEPTHS:
        assert len({row["checksum"] for row in rows if row["nodes"] == nodes}) == 1
    return rows


def admin_rows():
    rows = []
    for trial in range(1, 4):
        raw = (ROOT / f"contest-admin-{trial}.log").read_text(encoding="utf-8", errors="replace")
        assert "exit=0 domain_release=0" in raw
        assert "ADMIN_PASS verified=6 file_wakeups=3 heartbeat_wakeups=3" in raw
        trace = records(raw, "ADMIN_TRACE")
        assert [int(row["event"]) for row in trace] == [3, 1] * 3
        assert len({row["source"] for row in trace}) == len({row["report"] for row in trace}) == 1
        last_seq = 0
        for phase, row in enumerate(trace, 1):
            assert int(row["phase"]) == phase
            status = "healthy_" if phase in (3, 4) else "escalate"
            assert row["payload"] == f"{phase:02}:{status}"
            assert int(row["previous_seq"]) == last_seq
            assert int(row["start_seq"]) > last_seq
            last_seq = int(row["decision_seq"])
            assert last_seq - int(row["start_seq"]) == 4
            rows.append({"trial": trial, **row})
    return rows


def plot(rows):
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "svg.fonttype": "path", "axes.axisbelow": True})
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5), layout="constrained")
    summary = []
    for method, (color, marker) in enumerate((("#315F91", "o"), ("#B26925", "^"), ("#0D8175", "s"))):
        times, calls = [], []
        for depth in DEPTHS:
            group = [row for row in rows if row["method"] == method and row["nodes"] == depth]
            latency = [row["us_per_node"] for row in group]
            times.append(latency)
            calls.append(group[0]["query_calls_measured_loop"])
            summary.append(dict(nodes=depth, method=method, median_us=median(latency),
                                min_us=min(latency), max_us=max(latency), context_query_calls=calls[-1]))
        values = [median(group) for group in times]
        limits = [[value - min(group) for value, group in zip(values, times)],
                  [max(group) - value for value, group in zip(values, times)]]
        axes[0].errorbar(DEPTHS, values, yerr=limits, color=color, marker=marker,
                         capsize=4, label=METHODS[method])
        axes[1].plot(DEPTHS, calls, color=color, marker=marker)
    axes[0].set(title="每节点耗时（中位数与范围）", ylabel="微秒 / 节点")
    axes[1].set(title="等量读取的系统调用数", ylabel="查询调用次数 / 32,768 次读取")
    for ax in axes:
        ax.set(yscale="log", xlabel="Context Path 节点数", xticks=DEPTHS)
        ax.grid(axis="y", alpha=.24)
    axes[0].legend(frameon=False, fontsize=8, loc="center right")
    fig.suptitle("Context Path 三组读取对照 · 每组每档 6 批", fontsize=14, fontweight="bold")
    for extension in ("png", "svg"):
        fig.savefig(ROOT / f"12_Context_Path读取对照.{extension}", dpi=190, facecolor="white")
    return summary


if __name__ == "__main__":
    context = context_rows()
    admin = admin_rows()
    save_csv("赛题_Context读取原始数据.csv", context)
    save_csv("赛题_管理员执行链.csv", admin)
    summary = plot(context)
    save_csv("赛题_Context读取统计.csv", summary)
    print(f"Validated {len(context)} Context Path batches and {len(admin)} administrator cycles")
    for row in summary:
        if row["nodes"] == 128:
            print(row)
