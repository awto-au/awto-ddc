#!/usr/bin/env python3
"""Where gnome-shell's threads wait in the kernel while an NVIDIA I2C load runs (#406).

  nvidia_stall_stacks.py run [--secs 5] [--kind w1]   load (nvidia_stall_probe.py yield --ms 0) + root stack sampler
  nvidia_stall_stacks.py sample --pid P --secs S --out F   (root) sample /proc/P/task/*/{stat,wchan,stack} every 20 ms

Read-only: the load is the stall probe's EDID reads on unit 3's bus. Log: tmp/logs/nvidia_stall_stacks.log
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("AWTO_DDC_REPO") or Path(__file__).resolve().parent.parent)
LOG = ROOT / "tmp/logs/nvidia_stall_stacks.log"
SAMPLE_S = 0.020          # stack sample period: shorter than one I2C message (~21 ms)
NV_MARK = ("nvidia", "nv_", "rm_", "os_acquire", "rwsem", "down_", "mutex", "nvkms")


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def read(p: Path) -> str:
    try:
        return p.read_text()
    except OSError:
        return ""


def sample(pid: int, secs: float, out: Path) -> None:
    rows, end = [], time.monotonic() + secs
    while time.monotonic() < end:
        t = time.monotonic()
        for task in Path(f"/proc/{pid}/task").iterdir():
            stat = read(task / "stat")
            state = stat.rsplit(")", 1)[-1].split()[0] if stat else "?"
            rows.append({"t": t, "tid": task.name, "comm": read(task / "comm").strip(), "state": state,
                         "wchan": read(task / "wchan").strip(), "stack": read(task / "stack").strip().splitlines()})
        time.sleep(max(0.0, SAMPLE_S - (time.monotonic() - t)))
    out.write_text(json.dumps(rows))


def run(secs: float, kind: str) -> int:
    pid = int(subprocess.check_output(["pgrep", "-x", "gnome-shell"]).split()[0])
    out = ROOT / f"tmp/logs/nvidia_stall_stacks.{time.strftime('%Y%m%d-%H%M%S')}.json"
    log(f"run: gnome-shell pid {pid}, load {kind} back to back {secs} s, sampling every {SAMPLE_S * 1000:.0f} ms -> {out}")
    sampler = subprocess.Popen(["sudo", "-n", sys.executable, __file__, "sample", "--pid", str(pid),
                                "--secs", str(secs + 1.0), "--out", str(out)])
    probe = subprocess.run(["/usr/bin/python3", str(ROOT / "scripts/nvidia_stall_probe.py"), "yield", "--ms", "0",
                            "--secs", str(secs), "--kind", kind], capture_output=True, text=True, check=False)
    sampler.wait()
    log("probe: " + " | ".join(probe.stdout.strip().splitlines()[-4:]))
    rows = json.loads(out.read_text())
    blocked = [r for r in rows if r["state"] == "D" or any(m in " ".join(r["stack"]) for m in NV_MARK)]
    log(f"samples {len(rows)}, blocked-or-nvidia samples {len(blocked)}")
    tops = collections.Counter((r["comm"], r["wchan"], " <- ".join(s.split("]", 1)[-1].split("+")[0].strip()
                                for s in r["stack"][:6])) for r in blocked)
    for (comm, wchan, stk), n in tops.most_common(12):
        log(f"{n:5d}  {comm:16s} wchan={wchan}  {stk}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--secs", type=float, default=5.0)
    r.add_argument("--kind", default="w1")
    s = sub.add_parser("sample")
    s.add_argument("--pid", type=int, required=True)
    s.add_argument("--secs", type=float, required=True)
    s.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    if a.cmd == "sample":
        sample(a.pid, a.secs, a.out)
        return 0
    return run(a.secs, a.kind)


if __name__ == "__main__":
    sys.exit(main())
