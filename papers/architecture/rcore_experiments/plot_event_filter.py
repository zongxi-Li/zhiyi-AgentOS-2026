from pathlib import Path
import csv
import statistics as stats

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

root = Path(__file__).resolve().parent
font = Path(r"C:/Windows/Fonts/msyh.ttc")
if font.exists():
    font_manager.fontManager.addfont(font)
    plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                     "axes.axisbelow": True, "svg.fonttype": "path", "font.size": 10})

def rows(marker):
    for line in (root / "filter-monitor.log").read_text(encoding="utf8", errors="replace").splitlines():
        if line.startswith(marker + " "):
            yield {k: int(v) for k, v in (token.split("=", 1) for token in line.split()[1:])}

def table(name, records):
    with (root / (name + ".csv")).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)

def key(row):
    return row["rate"], row["trial"], row["method"]

writes = {key(row): row for row in rows("FILTER_WRITE")}
results = list(rows("FILTER"))
assert len(results) == len(writes) == 90
assert {key(row) for row in results} == writes.keys()
for row in results:
    write = writes[key(row)]
    assert write["noise_writes"] == row["rate"]
    assert row["dropped"] == 0
    row["write_started_ms"] = write["written"]
    row["idle_window_ms"] = write["written"] - write["began"]
    row["latency_ms"] = row["detected"] - write["written"]
    row["non_target_work"] = row["empty_checks"] + row["irrelevant_wakes"]
    assert row["latency_ms"] >= 0
    if row["method"] == 1:
        assert row["irrelevant_wakes"] == row["rate"]
    if row["method"] == 2:
        assert row["non_target_work"] == 0
table("文件事件过滤原始数据", results)

rates = [0, 5, 10, 20, 40]
methods = [
    (0, "50 ms 轮询", "#315F91", "o"),
    (1, "同域订阅＋用户态过滤", "#B26925", "^"),
    (2, "内核按文件过滤", "#0D8175", "s"),
]
fig, axes = plt.subplots(1, 3, figsize=(13.2, 4.5), layout="constrained")
summary = []
for method, label, color, marker in methods:
    groups = [[r for r in results if r["method"] == method and r["rate"] == rate] for rate in rates]
    for rate, group in zip(rates, groups):
        assert sorted(r["trial"] for r in group) == list(range(6))
        latencies = [r["latency_ms"] for r in group]
        summary.append({
            "method":method, "noise_writes_per_round":rate, "trials":len(group),
            "median_empty_checks":stats.median(r["empty_checks"] for r in group),
            "median_irrelevant_wakes":stats.median(r["irrelevant_wakes"] for r in group),
            "median_dispatches":stats.median(r["dispatches"] for r in group),
            "median_latency_ms":stats.median(latencies),
            "min_latency_ms":min(latencies), "max_latency_ms":max(latencies),
        })
    for ax, metric in zip(axes, ("non_target_work", "dispatches", "latency_ms")):
        samples = [[r[metric] for r in group] for group in groups]
        medians = [stats.median(sample) for sample in samples]
        if metric == "latency_ms":
            ax.errorbar(rates, medians, yerr=[[m-min(a) for m,a in zip(medians,samples)],
                        [max(a)-m for m,a in zip(medians,samples)]], color=color,
                        marker=marker, capsize=4, linewidth=1.8, label=label)
        else:
            ax.plot(rates, medians, color=color, marker=marker, linewidth=1.8, label=label)
for ax, (title, label) in zip(axes, (
        ("A  非目标活动", "无效查询或无关事件处理次数"),
        ("B  调度开销", "等待到检测的调度次数"),
        ("C  目标响应（中位数与最小–最大值）", "写入到检测的延迟（ms）"),
)):
    ax.set(title=title, ylabel=label, xlabel="每轮无关文件写入次数（约 1 秒）", xticks=rates)
    ax.grid(axis="y", alpha=.2)
axes[0].legend(frameon=False, fontsize=9)
fig.suptitle("文件事件过滤三组对照 · 每组每档 6 轮", fontsize=16, fontweight="bold")
for ext in ("png", "svg"):
    fig.savefig(root / f"07_文件级事件过滤对照.{ext}", dpi=190, facecolor="white")
table("文件事件过滤统计", summary)
for row in summary:
    if row["noise_writes_per_round"] == 40:
        print(row)
