"""Validate QEMU inspection records and generate figures 08 and 09."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager


ROOT = Path(__file__).resolve().parent
COUNTS = (1, 4, 8, 16)
LOADS = (0, 20)
METHODS = (
    (0, "50 ms 定时轮询", "#315F91", "o"),
    (1, "同域订阅＋用户态过滤", "#B26925", "^"),
    (2, "内核按文件过滤", "#0D8175", "s"),
)
EXTENDED = (
    (3, "10 ms 轮询", "#7956A6", "D"),
    (0, "50 ms 轮询", "#315F91", "o"),
    (4, "100 ms 轮询", "#706959", "v"),
    (5, "退避轮询 10–100 ms", "#287FAD", "P"),
    (1, "同域订阅＋各自过滤", "#B26925", "^"),
    (6, "同域订阅＋集中分发", "#B54469", "X"),
    (2, "内核按文件过滤", "#0D8175", "s"),
)
PHASES = 4
REPEATS = 6
ROUND_KEY = ("n", "noise", "trial", "method")
REPORT_KEY = (*ROUND_KEY, "worker", "phase")
WORKER_KEY = (*ROUND_KEY, "worker")


def parse_log(path):
    data = {name: [] for name in ("INPUT", "REPORT", "WORKER", "ROUND", "DISPATCHER")}
    raw = path.read_text(encoding="utf-8", errors="replace")
    for line in raw.splitlines():
        if line.startswith("INSPECT_"):
            head, *fields = line.split()
            data[head.removeprefix("INSPECT_")].append(
                {key: int(value) for key, value in (field.split("=", 1) for field in fields)}
            )
    assert "exit=0 domain_release=0" in raw
    return data


def index(records, fields):
    result = {tuple(row[field] for field in fields): row for row in records}
    assert len(result) == len(records), f"duplicate records for {fields}"
    return result


def save_csv(name, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def collect(log, methods, repeats):
    starts = index(log["INPUT"], REPORT_KEY)
    completions = index(log["REPORT"], REPORT_KEY)
    workers = index(log["WORKER"], WORKER_KEY)
    rounds = index(log["ROUND"], ROUND_KEY)
    dispatchers = index(log["DISPATCHER"], ROUND_KEY)
    expected_rounds = {(n, load, trial, method) for n in COUNTS for load in LOADS
                       for trial in range(repeats) for method, *_ in methods}
    expected_workers = {(*key, worker) for key in expected_rounds for worker in range(key[0])}
    expected_reports = {(*key, phase) for key in expected_workers for phase in range(1, PHASES + 1)}
    assert rounds.keys() == expected_rounds
    assert dispatchers.keys() == {key for key in expected_rounds if key[-1] == 6}
    assert workers.keys() == expected_workers
    assert starts.keys() == completions.keys() == expected_reports
    per_report, per_round = [], []
    for key, run in sorted(rounds.items()):
        n, _, _, method = key
        verified = run["verified"]
        assert verified == n * PHASES
        active_ms = 0
        empty, unrelated, dropped = 0, 0, 0
        for phase in range(1, PHASES + 1):
            phase_starts, phase_ends = [], []
            for worker in range(n):
                report_key = (*key, worker, phase)
                written = starts[report_key]["written"]
                row = completions[report_key]
                latency = row["completed"] - written
                assert latency >= 0
                if method == 2:
                    assert row["unrelated"] == 0
                phase_starts.append(written)
                phase_ends.append(row["completed"])
                empty += row["empty"]
                unrelated += row["unrelated"]
                dropped += row["dropped"]
                per_report.append({**row, "written": written, "latency_ms": latency})
            if phase == PHASES:
                assert max(phase_ends) - min(phase_ends) < 300, "worker logs may overlap the measurement window"
                if method == 6:
                    assert max(phase_ends) - dispatchers[key]["completed"] < 300
            active_ms += max(phase_ends) - min(phase_starts)
        assert 0 < active_ms <= run["duration"]
        dispatches = sum(workers[(*key, i)]["dispatches"] for i in range(n))
        worker_dispatches = dispatches
        if method == 6:
            dispatcher = dispatchers[key]
            assert dispatcher["forwarded"] == verified
            dispatches += dispatcher["dispatches"]
            unrelated += dispatcher["unrelated"]
            dropped += dispatcher["dropped"]
        per_round.append({**run, "active_ms": active_ms, "dispatches": dispatches,
                          "worker_dispatches": worker_dispatches,
                          "empty": empty, "unrelated": unrelated, "dropped": dropped,
                          "reports_per_active_second": verified * 1000 / active_ms,
                          "reports_per_wall_second": verified * 1000 / run["duration"],
                          "dispatches_per_report": dispatches / verified})
    return per_report, per_round


def summarize(reports, rounds, methods, repeats):
    summary = []
    for n in COUNTS:
        for noise in LOADS:
            for method, *_ in methods:
                def in_cell(row):
                    return (row["n"], row["noise"], row["method"]) == (n, noise, method)

                group = [row for row in rounds if in_cell(row)]
                latencies = sorted(row["latency_ms"] for row in reports if in_cell(row))
                expected = PHASES * n * repeats
                verified = sum(row["verified"] for row in group)
                assert len(latencies) == expected == verified
                summary.append(dict(
                    n=n, noise=noise, method=method, repeats=len(group),
                    expected=expected, verified=verified, success_percent=verified / expected * 100,
                    median_active_rate=median(row["reports_per_active_second"] for row in group),
                    median_wall_rate=median(row["reports_per_wall_second"] for row in group),
                    p50_latency_ms=median(latencies), p95_latency_ms=latencies[math.ceil(expected * .95) - 1],
                    median_dispatches_per_report=median(row["dispatches_per_report"] for row in group),
                    median_non_target_per_report=median((row["empty"] + row["unrelated"]) / row["verified"]
                                                        for row in group),
                    dropped=sum(row["dropped"] for row in group),
                ))
    return summary


def plot(summary, filename, title, metrics, methods):
    fig, axes = plt.subplots(2, 2, figsize=(11.2, 6.8), sharex=True, sharey="col", layout="constrained")
    cells = index(summary, ("n", "noise", "method"))
    for row, noise in enumerate(LOADS):
        for column, (metric, label) in enumerate(metrics):
            ax = axes[row, column]
            for method, method_label, color, marker in methods:
                values = [cells[(n, noise, method)][metric] for n in COUNTS]
                ax.plot(COUNTS, values, label=method_label, color=color, marker=marker,
                        lw=1.8, markerfacecolor="white", markeredgewidth=1.7)
            ax.set(title=f"每批额外写入 {noise} 次", ylabel=label, xticks=COUNTS)
            ax.tick_params(labelleft=True)
            ax.grid(axis="y", alpha=.22)
            if row == 1:
                ax.set_xlabel("并发巡检 Agent 数")
    fig.suptitle(title, fontsize=16, fontweight="bold")
    if len(methods) > 3:
        handles, labels = axes[0, 0].get_legend_handles_labels()
        fig.legend(handles, labels, loc="outside lower center", ncols=4, frameon=False, fontsize=9)
    else:
        axes[0, 0].legend(loc="center right", frameon=False, fontsize=9)
    for extension in ("png", "svg"):
        fig.savefig(ROOT / f"{filename}.{extension}", dpi=190, facecolor="white")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true", help="read the seven-strategy run")
    options = parser.parse_args()
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.axisbelow": True, "svg.fonttype": "path", "font.size": 10})
    methods, repeats = (EXTENDED, 4) if options.extended else (METHODS, REPEATS)
    log = ROOT / ("extended-monitor.log" if options.extended else "inspection-monitor.log")
    reports, rounds = collect(parse_log(log), methods, repeats)
    summary = summarize(reports, rounds, methods, repeats)
    prefix = "七组巡检" if options.extended else "并发巡检"
    save_csv(prefix + "逐报告数据.csv", reports)
    save_csv(prefix + "逐轮数据.csv", rounds)
    save_csv(prefix + "统计.csv", summary)
    responses = "10_七组巡检吞吐与响应" if options.extended else "08_并发巡检吞吐与响应"
    scheduling = "11_七组巡检调度与无效工作" if options.extended else "09_并发巡检调度与无效工作"
    subject = "多 Agent 文件巡检七组对照" if options.extended else "多 Agent 文件巡检"
    plot(summary, responses, subject + " · 吞吐与响应",
         (("median_active_rate", "有效处理速率（报告 / 秒）"), ("p95_latency_ms", "写入到报告 P95（ms）")), methods)
    plot(summary, scheduling, subject + " · 调度与无效工作",
         (("median_dispatches_per_report", "Agent 调度次数 / 报告"),
          ("median_non_target_per_report", "空查或无关事件处理次数 / 报告")), methods)
    print(f"Validated {len(reports)} reports in {len(rounds)} rounds")
    for row in summary:
        if (row["n"], row["noise"]) == (16, 20):
            print(row)


if __name__ == "__main__":
    main()
