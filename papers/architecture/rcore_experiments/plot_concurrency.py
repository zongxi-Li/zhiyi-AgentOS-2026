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
plt.rcParams.update({"axes.spines.top":False, "axes.spines.right":False,
                     "axes.axisbelow":True, "svg.fonttype":"path", "font.size":11})

def read(log, marker):
    records = []
    for line in (root / log).read_text(encoding="utf8", errors="replace").splitlines():
        if line.startswith(marker + " "):
            records.append(dict(token.split("=", 1) for token in line.split()[1:]))
    return records

def table(name, records):
    with (root / (name + ".csv")).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)

def save(fig, name):
    for ext in ("png", "svg"):
        fig.savefig(root / (name + "." + ext), dpi=195, facecolor="white")

methods = [("poll50","50 ms 轮询","#315F91"),("event","内核事件等待","#0D8175")]
ns = [1, 4, 8, 16]
conc = read("indexed-monitor.log", "CONC")
writes = read("indexed-monitor.log", "CONC_WRITE")
noise = read("indexed-monitor.log", "NOISE")
def key(row):
    return tuple(row[name] for name in ("n","trial","method","worker"))
written = {key(r):int(r["written"]) for r in writes}
assert len(conc) == len(written) == 2 * 8 * sum(ns)
assert len(noise) == 32
assert all(int(r["still_waiting"]) == int(r["n"]) for r in noise)
for row in conc:
    row["latency_ms"] = int(row["detected"]) - written[key(row)]
    assert row["latency_ms"] >= 0
table("多Agent原始数据", conc)
table("无关变更验证", noise)
summary = []
fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), layout="constrained")
for method, label, color in methods:
    dispatches, p95 = [], []
    for n in ns:
        samples = [r for r in conc if r["method"] == method and int(r["n"]) == n]
        assert len(samples) == 8*n
        totals = [sum(int(r["dispatches"]) for r in samples if int(r["trial"]) == t) for t in range(8)]
        idle_polls = [sum(int(r["empty_polls"]) for r in samples if int(r["trial"]) == t) for t in range(8)]
        tail = stats.quantiles([int(r["latency_ms"]) for r in samples], n=100, method="inclusive")[94]
        dispatches.append(stats.median(totals))
        p95.append(tail)
        summary.append({"agents":n, "method":method, "trials":8, "agent_samples":len(samples),
                        "median_total_dispatches":dispatches[-1], "median_empty_queries":stats.median(idle_polls),
                        "p95_latency_ms":round(tail,2)})
    for ax, series in zip(axes, (dispatches, p95)):
        ax.plot(ns, series, color=color, label=label, linewidth=2, marker="o")
axes[0].set(title="A  等待到开始处理的调度", ylabel="每轮总调度次数（中位数）")
axes[1].set(title="B  写入到开始处理的延迟", ylabel="P95 延迟（ms）")
for ax in axes:
    ax.set(xlabel="并发 Agent 数", xticks=ns)
    ax.grid(axis="y", alpha=.2)
axes[0].legend(frameon=False)
fig.suptitle("多 Agent 并发等待 · 每档 8 轮", fontsize=16, fontweight="bold")
save(fig,"05_多Agent并发等待")
table("多Agent并发统计",summary)
for row in summary:
    if row["agents"]==16: print(row)

maint = []
variants = [("indexed","维护索引","#0D8175"),("scan","关闭索引维护","#B26925")]
operations = [("create","创建文件"),("tag","修改标签"),("write","覆盖正文"),("query","查询一个文件")]
for variant, _, _ in variants:
    for row in read(f"{variant}-bench.log", "MAINT"):
        row["variant"] = variant
        row["ms_per_op"] = int(row["elapsed_ms"]) / int(row["rounds"])
        maint.append(row)
assert len(maint) == 64
table("索引维护原始数据",maint)
summary = []
fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.3), layout="constrained", gridspec_kw={"width_ratios":[2.3,1]})
for j,(variant,label,color) in enumerate(variants):
    vals = []
    for op, _ in operations:
        samples = [r["ms_per_op"] for r in maint if r["variant"] == variant and r["op"] == op]
        assert len(samples)==8
        vals.append((stats.median(samples),min(samples),max(samples)))
        summary.append({"variant":variant,"operation":op,"median_ms":round(vals[-1][0],4),
                        "min_ms":round(vals[-1][1],4),"max_ms":round(vals[-1][2],4)})
    for axis, group in zip(axes,(vals[:3], vals[3:])):
        offset = -.17 if j==0 else .17
        mid = [t[0] for t in group]
        axis.bar([i+offset for i in range(len(group))],mid,width=.32,color=color,label=label,
                 yerr=[[m-t[1] for m,t in zip(mid,group)],[t[2]-m for m,t in zip(mid,group)]],capsize=4)
axes[0].set(title="A  写入与维护操作",xticks=range(3),xticklabels=[label for _,label in operations[:3]],
            ylabel="每次操作耗时（ms）")
axes[1].set(title="B  读取路径",xticks=[0],xticklabels=[operations[3][1]],ylabel="每次操作耗时（ms）")
for ax in axes: ax.grid(axis="y",alpha=.2)
axes[0].legend(frameon=False)
fig.suptitle("维护属性索引的成本与查询收益 · 每组 8 批",fontsize=16,fontweight="bold")
save(fig,"06_索引维护成本")
table("索引维护统计",summary)
for row in summary: print(row)
