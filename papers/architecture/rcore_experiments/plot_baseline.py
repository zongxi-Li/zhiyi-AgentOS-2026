from pathlib import Path
import csv
import statistics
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
                     "axes.axisbelow": True, "svg.fonttype": "path", "font.size": 11})
records = []
for line in (root / "baseline-bench.log").read_text(encoding="utf8", errors="replace").splitlines():
    if line.startswith("BASELINE "):
        row = dict(word.split("=", 1) for word in line.split()[1:])
        row["ms_per_query"] = int(row["elapsed_ms"]) / int(row["rounds"])
        records.append(row)

sizes = [32, *range(64, 1025, 64)]
methods = [
    ("paged", "分页遍历＋用户态筛选", "#315F91"),
    ("scan", "内核查询＋全量扫描", "#B26925"),
    ("indexed", "内核查询＋属性索引", "#0D8175"),
]
assert len(records) == len(sizes) * len(methods) * 2 * 6
with (root / "三组基线原始数据.csv").open("w", newline="", encoding="utf-8-sig") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)

fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharey=True, layout="constrained")
summaries = []
for ax, (workload, title) in zip(axes, (("single", "A  仅命中 1 个文件"), ("cohort", "B  命中 12.5% 的文件"))):
    for method, label, color in methods:
        groups = [[r for r in records if r["workload"] == workload and r["method"] == method
                   and int(r["size"]) == size] for size in sizes]
        assert all(sorted(int(r["batch"]) for r in group) == list(range(6)) for group in groups)
        for size, group in zip(sizes, groups):
            assert {int(r["matches"]) for r in group} == {1 if workload == "single" else size // 8}
        values = [[r["ms_per_query"] for r in group] for group in groups]
        medians = [statistics.median(v) for v in values]
        for size, v, median in zip(sizes, values, medians):
            summaries.append({"workload": workload, "method": method, "files": size,
                              "median_ms": round(median, 4), "min_ms": min(v), "max_ms": max(v)})
        low = [m - min(v) for m, v in zip(medians, values)]
        high = [max(v) - m for m, v in zip(medians, values)]
        ax.errorbar(sizes, medians, yerr=[low, high], label=label, color=color, marker="o", markersize=4, capsize=3, linewidth=1.8)
    ax.set(title=title, xlabel="受保护文件总数", xticks=[32, *range(128, 1025, 128)])
    ax.grid(axis="y", alpha=.23)
axes[0].set_ylabel("每次查询耗时（ms）")
axes[0].legend(loc="upper left", frameon=False, fontsize=9)
fig.suptitle("rCore 文件查询三组基线 · 17 个规模点，每档 6 批 × 20 次", fontsize=16, fontweight="bold")
for ext in ("png", "svg"):
    fig.savefig(root / f"04_文件查询三组基线.{ext}", dpi=195, facecolor="white")
with (root / "三组基线统计.csv").open("w", newline="", encoding="utf-8-sig") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
    writer.writeheader()
    writer.writerows(summaries)
for row in summaries:
    if row["files"] == 1024:
        print(row)
