"""Run the contest Context Path benchmark and administrator workflow under QEMU."""
import argparse
import os
import select
import shutil
import signal
import subprocess
import time
from pathlib import Path


def run(work, name, guest_command, success_marker):
    image = work / f"contest-{name}.img"
    shutil.copyfile(work / "contest-pristine.img", image)
    command = ["make", "-C", "os", "run-existing", "OSCODE=0", "QEMU_FORWARD=",
               f"KERNEL_BIN={work / 'contest-os.bin'}", f"FS_IMG={image}"]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True)
    output = bytearray()
    sent = False
    try:
        with (work / f"contest-{name}.log").open("wb") as log:
            deadline = time.monotonic() + 360
            while time.monotonic() < deadline:
                if not select.select([process.stdout], [], [], 1)[0]:
                    continue
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                log.write(chunk)
                log.flush()
                output.extend(chunk)
                if b">> " in output and not sent:
                    process.stdin.write(guest_command + b"\n")
                    process.stdin.flush()
                    sent = True
                if sent and output.count(b">> ") >= 2:
                    break
        if success_marker not in output or output.count(b">> ") < 2:
            raise RuntimeError(output[-5000:].decode(errors="replace"))
        print(f"{name}: passed ({len(output)} bytes)", flush=True)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--mode", choices=("all", "context", "admin"), default="all")
    args = parser.parse_args()
    if args.mode in ("all", "context"):
        run(args.work, "context", b"context_read_bench", b"PATH_BENCH_PASS exit=0 domain_release=0")
    if args.mode in ("all", "admin"):
        for trial in range(1, 4):
            run(args.work, f"admin-{trial}", b"agent_demo monitor", b"exit=0 domain_release=0")


if __name__ == "__main__":
    main()
