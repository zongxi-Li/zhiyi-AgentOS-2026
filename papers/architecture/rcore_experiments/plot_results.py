from pathlib import Path
import csv
import statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

here = Path(__file__).resolve().parent
font = Path(r"C:/Windows/Fonts/msyh.ttc")
if font.exists():
    fm.fontManager.addfont(font)
    plt.rcParams["font.family"] = fm.FontProperties(fname=font).get_name()
plt.rcParams.update({"axes.unicode_minus": False, "svg.fonttype": "path", "axes.spines.top": False,
                     "axes.spines.right": False, "axes.axisbelow": True, "font.size": 11})
blue, teal, red, gray = "#315F91", "#0D8175", "#AF4650", "#536273"

def rows(mode, marker):
    result = []
    for line in (here / f"{mode}.log").read_text(encoding="utf8", errors="replace").splitlines():
        if line.startswith(marker + " "):
            result.append(dict(word.split("=", 1) for word in line.split()[1:]))
    return result

def table(name, records):
    with (here / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)

def save(fig, name):
    for ext in ("png", "svg"):
        fig.savefig(here / f"{name}.{ext}", dpi=190, bbox_inches="tight", facecolor="white")
    plt.close(fig)

s = rows("monitor", "SCHED")
triggers = {(r["trial"], r["period"]): r for r in rows("monitor", "TRIGGER")}
assert len(s) == len(triggers) == 120
for r in s:
    trigger = triggers[r["trial"], r["period"]]
    r["write_started_ms"] = trigger["written"]
    r["planned_wait_ms"] = trigger["planned_ms"]
    r["latency_ms"] = int(r["detected"]) - int(trigger["written"])
    assert r["latency_ms"] >= 0
table("调度原始数据", s)
labels = ["10 ms 轮询", "50 ms 轮询", "100 ms 轮询", "内核事件等待"]
groups = [[r for r in s if r["period"] == str(p)] for p in (10, 50, 100, 0)]
assert all(len(g) == 30 for g in groups)
fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), layout="constrained")
for ax, field, title, ylabel in zip(
    axes, ("dispatches", "latency_ms"),
    ("A  等待到开始处理的调度次数", "B  写入到开始处理的延迟"),
    ("调度次数（含恢复执行）", "延迟（ms）"),
):
    samples = [[int(r[field]) for r in g] for g in groups]
    boxes = ax.boxplot(samples, tick_labels=labels, patch_artist=True,
                       medianprops={"color":"#142B44","linewidth":1.7})
    for box, color in zip(boxes["boxes"], [blue, blue, blue, teal]):
        box.set(facecolor=color, alpha=.4, edgecolor=color)
    ax.set(title=title, ylabel=ylabel)
    ax.grid(axis="y", alpha=.23)
    print(field, [statistics.median(v) for v in samples], flush=True)
fig.suptitle("rCore 调度对照 · 每组 30 轮", fontsize=17, fontweight="bold")
save(fig, "01_事件等待与轮询")

idx = rows("bench", "INDEX")
assert len(idx) == 48
table("文件查询原始数据", idx)
counts = [32, 128, 512, 1024]
fig, ax = plt.subplots(figsize=(8.3, 4.7), layout="constrained")
for key, color, label in (("false", blue, "分页遍历＋用户态筛选"), ("true", teal, "内核属性索引")):
    vals = [[int(r["elapsed_ms"]) / int(r["rounds"]) for r in idx if int(r["size"]) == n and r["indexed"] == key] for n in counts]
    mid = [statistics.median(v) for v in vals]
    ax.errorbar(counts, mid, yerr=[[m-min(v) for m,v in zip(mid,vals)],[max(v)-m for m,v in zip(mid,vals)]],
                marker="o", capsize=5, color=color, linewidth=2, label=label)
    print(label, mid, flush=True)
ax.set(xticks=counts, xlabel="受保护文件总数", ylabel="每次查询耗时（ms）",
       title="属性索引与遍历 · 每档 6 批 × 20 次")
ax.grid(alpha=.23)
ax.legend(frameon=False)
save(fig, "02_属性索引与遍历")

lease = rows("lease", "LEASE_EVENT")
receipt = rows("lease", "LEASE_RECEIPT")[0]
events = {e["phase"]: e for e in lease}
assert [events[p]["code"] for p in ("read", "write", "expired")] == ["0","-13","-110"]
baseline = int(events["write"]["expiry"]) - 2000
table("租约原始数据", [{"phase": e["phase"], "ms": e["ms"], "code": e["code"]} for e in lease] +
      [{"phase": "expiry", "ms": events["write"]["expiry"], "code": ""}, {"phase": "receipt", "ms": receipt["ms"], "code": ""}])
fig, ax = plt.subplots(figsize=(10, 3.4), layout="constrained")
ax.axvspan(0, 2000, facecolor=teal, alpha=.12)
ax.hlines(0, -40, 2160, color=gray)
points = [(int(events["read"]["ms"])-baseline, "读成功 (0)", teal, (34, 42)),
          (int(events["write"]["ms"])-baseline, "写入被拒 (−13)", red, (34, -50)),
          (2000, "租约到期", gray, (-75, 45)),
          (int(events["expired"]["ms"])-baseline, "过期读取被拒 (−110)", red, (-35, -52)),
          (int(receipt["ms"])-baseline, "退出后查到读取凭证", blue, (4, 70))]
for t, title, color, offset in points:
    ax.scatter(t, 0, zorder=3, color=color)
    ax.annotate(title, (t,0), xytext=offset, textcoords="offset points", ha="center", va="center",
                color=color, arrowprops={"arrowstyle":"-", "color":color, "lw":.8})
ax.set(xlim=(-100,2300), ylim=(-.55,.7), yticks=[], xlabel="距授予 2 秒租约的时间（ms）",
       title=f"文件 #{receipt['file']} · Worker 实例 {receipt['instance']} · 句柄 {receipt['handle']} · 读取 {receipt['bytes']} 字节")
ax.spines["left"].set_visible(False)
save(fig, "03_Worker只读租约时间轴")
