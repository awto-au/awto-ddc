#!/usr/bin/env python3
"""dev.py — canonical entry point for awto-ddc (awto dev.py convention).

AI agents: run `./dev.py describe` for machine-readable JSON help.
Humans: run `./dev.py --help`.

All output is timestamped in LOCAL time and mirrored to ./tmp/logs/dev.log.

Scaffold usage:
    cp awto-dan/dev.py-template/dev.py  <repo>/dev.py
    cp awto-dan/dev.py-template/test_dev.py <repo>/tests/
    - set PROJECT below
    - edit the STEPS table; that is the ONLY place build/test commands live

Everything else (help, describe, gate, ci, logging, exit codes) is generic
and should not need editing.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT = "awto-ddc"


def _repo_root() -> Path:
    """Three-tier resolution (awto-dan#35): env override, git toplevel,
    file-relative. Works at <repo>/dev.py AND <repo>/scripts/dev.py.
    Never VSCODE_CWD — that is the launch directory, not the workspace."""
    env = os.environ.get(f"{PROJECT.upper().replace('-', '_')}_REPO")
    if env:
        p = Path(env).expanduser().resolve()
        if p.is_dir():
            return p
    here = Path(__file__).resolve().parent
    try:
        # local .git read, ~1 ms warm; 0.25 s covers a cold first exec.
        # On expiry/absence: file-relative fallback below.
        out = subprocess.run(["git", "-C", str(here), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=0.25, check=False)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return here.parent if here.name == "scripts" else here


REPO = _repo_root()
sys.path.insert(0, str(REPO / "scripts"))
import disk_guard
import flash_registry
import host_pixel_format
import i2cbus
import unit_ops

TMP = REPO / "tmp"           # scratch, pidfiles
LOGS = TMP / "logs"          # logs, per the ./tmp/logs/ rule
LOG = LOGS / "dev.log"

# --------------------------------------------------------------------------
# STEPS — the only project-specific part.
#
# Each entry: command name -> (summary, argv, accepts_extra_args)
# argv of [] means "not configured for this project"; such a step SKIPS
# rather than fails, so a fresh scaffold runs green before you fill it in.
# Swap for your build system: cargo / pytest / west / npm / make ...
# --------------------------------------------------------------------------
# Ships UNCONFIGURED ([]) so a fresh copy runs green immediately: every step
# SKIPs, `ci` reports GO with skips listed, and you fill them in one at a time
# and watch each go from SKIP to ok. Replace [] with the real argv.
#
#   Rust    build ["cargo","build"]   test ["cargo","test","--workspace"]
#           lint  ["cargo","clippy","--all-targets"]   fmt ["cargo","fmt"]
#   Python  test  [sys.executable,"-m","pytest","-q"]  lint ["ruff","check","."]
#   Zephyr  build ["west","build"]     test ["west","build","-t","run_tests"]
STEPS: dict[str, tuple[str, list[str], bool]] = {
    "test":      ("dev.py contract tests",        [sys.executable, "-m", "pytest", "-q", "-n", "8", "tests"], True),
    "lint":      ("ruff on scripts/ + dev.py",    ["ruff", "check", "dev.py", "scripts"], True),
    "fmt-check": ("formatting check (no writes)", [], False),
    "fmt":       ("reformat in place",            [], False),
    "run":       ("build + execute",              [], True),
    "san":       ("sdcc_san self-test: synthetic races on the -DSDCC_SAN core (docs/sanitizer.md)",
                  [sys.executable, "scripts/san_test.py"], True),
    "speed":     ("offline cycle bench of fw images (fw_profile, docs/speed-bench.tsv)",
                  [sys.executable, "scripts/speed_bench.py"], True),
    "stats":     ("build + test statistics table of fw images (flash, IRAM, XDATA, stack, cycles/pass, busy %, free-run estimate; scripts/stats.py)",
                  [sys.executable, "scripts/stats.py"], True),
}

# gate = fail-fast, blocks a commit. First failure wins; fix that.
GATE = ["build", "test"]            # build first: the tests run on the gate's own image (AWTO_TEST_IMAGE, awto-ddc#339)
# ci = run-all-collect-all. Every leg runs even after a failure, then ONE
# GO/NO-GO. On hardware a re-run costs minutes and may not reproduce.
CI = ["lint", "test", "build"]

# --------------------------------------------------------------------------
# Logging — Tier A (dev tooling): local time, stderr + ./tmp/logs/dev.log,
# colour on TTY only, file copy always plain.
# --------------------------------------------------------------------------
_COLOR = {
    "FATAL": "\033[1;91m", "ERROR": "\033[31m", "WARN": "\033[33m",
    "INFO": "\033[97m", "DEBUG": "\033[94m", "ALERT": "\033[92m",
}
_RESET = "\033[0m"
_USE_COLOR = (
    sys.stderr.isatty()
    and not os.environ.get("NO_COLOR")
    and os.environ.get("CLICOLOR") != "0"
)


_ISO_START = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def _stamp() -> str:
    # Local zone incl. DST (AEST +1000 / AEDT +1100). Never hardcode the
    # offset and never use UTC here: a human reads these live.
    return datetime.now().astimezone().isoformat(timespec="milliseconds")   # 2026-11-15T00:38:13.275+11:00 (awto rule)


def log(msg: str, level: str = "INFO") -> None:
    line = f"{_stamp()}  {level:<5} [dev.py] {msg}"
    try:
        sys.stderr.write(f"{_COLOR.get(level, '')}{line}{_RESET}\n" if _USE_COLOR else line + "\n")
        sys.stderr.flush()
    except (OSError, ValueError):           # the shell that ran dev.py is gone: the log files below still fill (#96)
        pass
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        for p in (LOG, *([_UNIT_LOG] if _UNIT_LOG else [])):
            with p.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")      # file copy is ALWAYS plain
    except OSError:
        pass                                # never let logging kill the run
    if _UNIT_HELD:                          # #376: the unit's event file, tailed by the GUI window
        import unit_flock
        unit_flock.event(_UNIT_HELD, "log", f"{level} {msg}", tool=_TOOL)


_UNIT_LOG: Path | None = None               # tmp/logs/unit-<serial>.log once a command picks a unit (_unit)
_UNIT_HELD = ""                             # serial whose unit flock this process holds (_unit), "" = none
_CMD: list[str] = []                        # this run's command + arguments (main): the flock's holder record + job limit
_TOOL = "dev.py"
# commands whose waiters are refused at once instead of waiting (#376): they hold the unit for minutes (ISP, mains, video frames)
LONG_CMDS = ("flash", "deploy", "edid", "recover", "video-flash", "bl-sweep", "power-cycle")


SKIPPED = 125   # distinct from any real tool's exit code


LAST_BUILD: Path | None = None      # stem of the newest image cmd_build made in this process


def _export_test_image() -> None:
    """tests run on one image of this tree: $AWTO_TEST_IMAGE, else the newest build at HEAD, else one build (scripts/test_image.py)."""
    import test_image
    if os.environ.get("AWTO_TEST_IMAGE"):
        log(f"test image: $AWTO_TEST_IMAGE={os.environ['AWTO_TEST_IMAGE']}")
        return
    try:
        img = test_image.base()
    except test_image.ImageUnavailable as e:
        log(f"test image: none ({e}); image tests skip, naming the fw_image fixture", "WARN")
        return
    os.environ["AWTO_TEST_IMAGE"] = str(img.stem)
    log(f"test image: {img.name} (AWTO_TEST_IMAGE)")


def run_step(name: str, extra: list[str] | None = None) -> int:
    """Run one STEPS entry (or a project command by name). Returns its exit code, or SKIPPED."""
    if name not in STEPS:
        return COMMANDS[name]["fn"](list(extra or []))
    _summary, argv, takes_extra = STEPS[name]
    if not argv:
        log(f"{name}: not configured for this project - skipped", "WARN")
        return SKIPPED
    if not shutil.which(argv[0]) and argv[0] != sys.executable:
        log(f"{name}: {argv[0]} not on PATH - skipped", "WARN")
        return SKIPPED
    cmd = argv + (list(extra) if (extra and takes_extra) else [])
    if name == "test":
        _export_test_image()
    log("run: " + " ".join(cmd))
    rc = subprocess.call(cmd, cwd=REPO)
    log(f"rc={rc}: " + " ".join(cmd), "INFO" if rc == 0 else "ERROR")
    return rc


# --------------------------------------------------------------------------
# Command registry — ONE source of truth. The decorator populates the table
# that drives dispatch, --help AND describe, so they cannot drift apart.
# --------------------------------------------------------------------------
COMMANDS: dict[str, dict] = {}


def command(summary: str, *, args: str = "", kind: str = "action"):
    def deco(fn):
        COMMANDS[fn.__name__.replace("cmd_", "").replace("_", "-")] = {
            "summary": summary, "args": args, "kind": kind, "fn": fn,
        }
        return fn
    return deco


@command("machine-readable command list (JSON, for AI agents)", kind="meta")
def cmd_describe(_extra: list[str]) -> int:
    print(json.dumps({
        "project": PROJECT,
        "schema": 1,
        "entrypoint": "./dev.py",
        "log": str(LOG.relative_to(REPO)),
        "exit_codes": {"0": "success", "2": "usage error",
                       "125": "step skipped (tool absent)", "other": "failure"},
        "commands": {
            name: {k: v for k, v in meta.items() if k != "fn"}
            for name, meta in COMMANDS.items()
        },
    }, indent=2))
    return 0


@command("check the toolchain is present; run this first when stuck", kind="meta")
def cmd_doctor(_extra: list[str]) -> int:
    log(f"project    : {PROJECT}")
    log(f"python     : {sys.version.split()[0]} ({sys.executable})")
    log(f"gil        : {'disabled (free-threaded)' if not sys._is_gil_enabled() else 'enabled'}"
        if hasattr(sys, "_is_gil_enabled") else "gil        : n/a (<3.13)")
    missing = []
    for name, (_s, argv, _e) in STEPS.items():
        if not argv:
            log(f"{name:10s} : not configured", "WARN")
        elif argv[0] == sys.executable or shutil.which(argv[0]):
            log(f"{name:10s} : {argv[0]} ok")
        else:
            log(f"{name:10s} : {argv[0]} MISSING", "ERROR")
            missing.append(argv[0])
    if missing:
        log(f"missing tools: {', '.join(sorted(set(missing)))}", "ERROR")
        return 1
    if not _host_time_service_ok():
        return 1
    log("doctor ok", "ALERT")
    return 0


def _host_time_service_ok() -> bool:
    """#358: host-time.service active, and its installed ExecStart = systemd/host-time.service of this tree; one line either way"""
    def sc(*a: str) -> str:
        return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True, check=False).stdout.strip()
    want = next((ln.split("=", 1)[1].strip() for ln in (REPO / "systemd/host-time.service").read_text().splitlines()
                 if ln.startswith("ExecStart=")), "")
    have = next((ln.split("=", 1)[1].strip() for ln in sc("cat", "host-time.service").splitlines() if ln.startswith("ExecStart=")), "")
    state = sc("is-active", "host-time.service") or "unknown"
    if state != "active" or have != want:
        log(f"host-time : service {state}; installed ExecStart {have or '(none)'!r}, repo {want!r} "
            f"(install: ln -sf {REPO}/systemd/host-time.service ~/.config/systemd/user/; systemctl --user daemon-reload; "
            f"systemctl --user restart host-time.service)", "ERROR")
        return False
    script = Path(want.split()[1]) if len(want.split()) > 1 else None
    same = script is not None and script.is_file() and script.read_bytes() == (REPO / "scripts/host_time.py").read_bytes()
    log("host-time : active, ExecStart = repo file" + ("" if same else f"; NOTE: it runs {script}, not this tree's host_time.py"))
    return True


@command("remove build output only (tmp/sdcc-port, tmp/fw/<serial>/ build dirs); images, maps, manifests, regs, logs kept",
         kind="action")
def cmd_clean(_extra: list[str]) -> int:
    # #52.17: tmp/ also holds frozen images, flash state, measurements and logs - not regenerable
    targets = [TMP / "sdcc-port"] + (sorted(p for p in FW.iterdir() if p.is_dir()) if FW.is_dir() else [])
    for path in targets:
        if path.exists():
            shutil.rmtree(path)
            log(f"removed {path.relative_to(REPO)}")
    return 0


def _script(name: str, extra: list[str]) -> int:
    return subprocess.call([sys.executable, str(REPO / "scripts" / name), *extra], cwd=REPO)


@command("reference monitor (devices.json `reference`, #390), read-only: standard DDC/CI Get of every code the GUI shows",
         args="[NAME]", kind="action")
def cmd_reference(extra: list[str]) -> int:
    return _script("reference_mon.py", extra)


@command("worktree sweep: dry-run list of every worktree (REMOVE = merged/twinned, clean, nothing changed for 3 h); --apply removes those",
         args="[--apply]", kind="action")
def cmd_worktree_sweep(extra: list[str]) -> int:
    return _script("worktree_sweep.py", extra)


@command("tmp/ audit (read-only): size, newest mtime, code / doc / issue citations per entry -> tmp/tmp_audit/<tree>-<sub>.tsv",
         args="[--tree <checkout>] [--sub scratch] [--refresh]", kind="action")
def cmd_tmp_audit(extra: list[str]) -> int:
    return _script("tmp_audit.py", extra)


@command("apply a tmp/ cleanup plan TSV (rm / waste to /mnt/1tnvme/wastebasket / move to a durable home / vendor); dry-run unless --apply",
         args="<plan.tsv> --base <tmp root> [--apply]", kind="action")
def cmd_tmp_cleanup(extra: list[str]) -> int:
    return _script("tmp_cleanup.py", extra)


@command("orphan scan of scripts/*.py (#304): used by code / docs only / referenced nowhere -> tmp/tmp_audit/orphans.tsv",
         kind="action")
def cmd_orphans(extra: list[str]) -> int:
    return _script("orphan_scripts.py", extra)


@command("fail-fast pre-commit gate: " + " + ".join(GATE) + "; --extensive also runs the EXTENSIVE firmware gate tier on the newest image (fw_gates --tier extensive)",
         args="[--extensive]", kind="aggregate")
def cmd_gate(extra: list[str]) -> int:
    os.environ["AWTO_TEST_STRICT"] = "1"        # an image test that cannot find its image FAILS here (fixture fw_image)
    for name in GATE:
        if name == "test" and LAST_BUILD is not None:
            os.environ["AWTO_TEST_IMAGE"] = str(LAST_BUILD)       # the gate's own build
        rc = run_step(name, ["--slow"] if name == "test" else None)
        if rc not in (0, SKIPPED):
            log(f"GATE FAILED at {name} (rc={rc})", "FATAL")
            return rc
    if _flag(extra, "--extensive"):
        imgs = sorted((p for p in FW.glob("*-be.bin") if not re.search(r"-(t0ev|clk\d+)-be\.bin$", p.name)), key=lambda p: p.stat().st_mtime)   # base images, not siblings
        if LAST_BUILD is not None:
            imgs = [LAST_BUILD.with_suffix(".bin")]       # the gate's own build, not a variant the tests built after it
            import test_image
            test_image.restore_port()                     # the link / iram gates read the asm of the last build: rebuild the base after a test variant
        if not imgs:
            log("GATE: --extensive needs a built image in tmp/fw", "FATAL")
            return 1
        rc = subprocess.run([sys.executable, str(REPO / "scripts/fw_gates.py"), str(imgs[-1].with_suffix("")), "--tier", "extensive", "--build-inputs"], check=False).returncode
        if rc:
            log(f"GATE FAILED at fw_gates --tier extensive ({imgs[-1].name})", "FATAL")
            return rc
    log("GATE PASSED", "ALERT")
    return 0


@command("merge-to-main check: the image's record is for this .bin, complete, tier extensive, no FAIL (a normal record is enough for flash only)",
         args="IMAGE.bin")
def cmd_merge_check(extra: list[str]) -> int:
    img = Path(extra[0]) if extra else None
    if img is None or not img.is_file():
        raise SystemExit("merge-check: IMAGE.bin required")
    rec = next((r for r in (FW / f"{img.stem}.gates.json", img.with_suffix(".gates.json")) if r.is_file()), None)
    if rec is None:
        raise SystemExit(f"merge-check: no record for {img.name}; run scripts/fw_gates.py {img.with_suffix('')} --tier extensive")
    d = json.loads(rec.read_text())
    failed = sorted(k for k, v in d["gates"].items() if v.get("result") == "FAIL")
    why = None
    if d.get("sha256") != hashlib.sha256(img.read_bytes()).hexdigest():
        why = "record is for another build"
    elif d.get("tier") != "extensive":
        why = f"tier is {d.get('tier', 'normal')}, extensive required"
    elif not d.get("complete"):
        why = "partial record"
    elif failed:
        why = "FAIL: " + ", ".join(failed)
    if why:
        raise SystemExit(f"merge-check: {img.name}: {why}")
    log(f"merge-check: {img.name} extensive record ok ({d.get('date')})")
    return 0


@command("run every leg, collect all results, one GO/NO-GO", kind="aggregate")
def cmd_ci(_extra: list[str]) -> int:
    results: dict[str, int] = {}
    for name in CI:
        results[name] = run_step(name)          # no early exit - that is the point
    failed = {k: v for k, v in results.items() if v not in (0, SKIPPED)}
    skipped = [k for k, v in results.items() if v == SKIPPED]
    log("-" * 52)
    for name, rc in results.items():
        state = "SKIP" if rc == SKIPPED else ("ok" if rc == 0 else f"FAIL rc={rc}")
        log(f"  {name:12s} {state}", "INFO" if rc in (0, SKIPPED) else "ERROR")
    if skipped:
        log(f"{len(skipped)} step(s) skipped: {', '.join(skipped)}", "WARN")
    if failed:
        log(f"NO-GO - {len(failed)} of {len(results)} failed: {', '.join(failed)}", "FATAL")
        return 1
    log("GO", "ALERT")
    return 0


@command("verify dev.py's own contract (help/describe/exit codes)", kind="meta")
def cmd_selftest(_extra: list[str]) -> int:
    failures = []

    def check(label: str, cond: bool) -> None:
        log(f"  {label}: {'ok' if cond else 'FAIL'}", "INFO" if cond else "ERROR")
        if not cond:
            failures.append(label)

    out = subprocess.run([sys.executable, __file__, "describe"],
                         capture_output=True, text=True, cwd=REPO, check=False)
    check("describe exits 0", out.returncode == 0)
    try:
        doc = json.loads(out.stdout)
        check("describe emits valid JSON", True)
        check("describe has project+commands", {"project", "commands"} <= doc.keys())
        check("every command documented", all(
            m.get("summary") for m in doc.get("commands", {}).values()))
    except json.JSONDecodeError:
        check("describe emits valid JSON", False)

    h = subprocess.run([sys.executable, __file__, "--help"],
                       capture_output=True, text=True, cwd=REPO, check=False)
    check("--help exits 2 (usage)", h.returncode == 2)
    check("--help lists commands", all(c in h.stdout for c in COMMANDS))

    # #72: every non-step command's --help is side-effect free (intercepted in main(), handler never called)
    # timeout: help prints in <1 s; 30 s only stops a handler that ran anyway (raises -> selftest fails loudly)
    bad = [n for n, m in COMMANDS.items() if m["kind"] != "step" and n != "selftest"
           and subprocess.run([sys.executable, __file__, n, "--help"], capture_output=True, text=True,
                              cwd=REPO, timeout=30, check=False).returncode != 0]
    check(f"action --help exits 0 without running ({', '.join(bad) or 'all'})", not bad)

    u = subprocess.run([sys.executable, __file__, "no-such-command"],
                       capture_output=True, text=True, cwd=REPO, check=False)
    check("unknown command exits 2", u.returncode == 2)

    check("registry has no duplicate handlers",
          len({m["fn"] for m in COMMANDS.values()}) == len(COMMANDS))

    if failures:
        log(f"selftest FAILED: {', '.join(failures)}", "FATAL")
        return 1
    log("selftest ok", "ALERT")
    return 0


# --------------------------------------------------------------------------
# awto-ddc: firmware build + test-unit loop (#26). Units: scripts/devices.json.
# --------------------------------------------------------------------------
SDCC_BE_BIN = "/usr/local/bin"     # awto-sdcc main (= dev.py build SDCC_INSTALL)
FW = TMP / "fw"
MODES = {"1080p50": "1920x1080@50.000", "1080p60": "1920x1080@60.000", "4k30": "3840x2160@30.000",
         "4k60": "3840x2160@60.000", "4k5994": "3840x2160@59.940",
         "off": "off"}                  # off: remove the connector from the desktop, other monitors unchanged


def _say(msg: str) -> None:
    """a client line, timestamped like every dev.py line unless it already starts with an ISO time (tool output does)"""
    for ln in str(msg).splitlines() or [""]:
        print(ln if _ISO_START.match(ln) or not ln.strip() else f"{_stamp()}  {ln}", flush=True)


def _devices_json() -> Path:
    return _devices_json_of(REPO)


@functools.cache
def _devices_json_of(repo: Path) -> Path:
    """One unit table for every worktree: the main checkout's (#486: a stale worktree copy re-applied old unit settings
    after its flashes; as flash_state.manifest_path, #434). Not a git checkout (tests) / no main copy: this checkout's."""
    own = repo / "scripts/devices.json"
    try:
        c = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=repo, capture_output=True,
                           text=True, timeout=5, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return own
    p = Path(c).parent / "scripts/devices.json"
    return p if p.is_file() else own


def _units() -> dict:
    return json.loads(_devices_json().read_text())["units"]


def _references() -> dict:
    """devices.json `reference`: monitors that are not awto units (#390); a table without the file (tests) has none"""
    try:
        return json.loads(_devices_json().read_text()).get("reference", {})
    except OSError:
        return {}


def _opt(extra: list[str], flag: str, default=None):
    """--flag VALUE from extra (removed); --flag alone -> True."""
    if flag not in extra:
        return default
    i = extra.index(flag)
    extra.pop(i)
    if i < len(extra) and not extra[i].startswith("--"):
        return extra.pop(i)
    return True


def _flag(extra: list[str], flag: str) -> bool:
    """Boolean --flag (removed); never consumes the next argument (--full once swallowed the image path)."""
    if flag in extra:
        extra.remove(flag)
        return True
    return False


def _image_arg(extra: list[str]) -> list[str]:
    """What is left after options: at most one existing .bin; anything else (--help, typos) is refused."""
    bad = [x for x in extra if x.startswith("-")] + extra[1:]
    if bad:
        raise SystemExit(f"unknown/extra argument(s) {bad}; nothing done")
    if extra:
        p = Path(extra[0]) if Path(extra[0]).is_absolute() else (Path.cwd() / extra[0])
        if p.suffix != ".bin" or not p.is_file():
            raise SystemExit(f"image {extra[0]!r} is not an existing .bin; nothing done")
        return [str(p.resolve())]
    return []


def _default_unit() -> str:
    """No --unit: the first test unit in devices.json (a working screen is never a default)."""
    return next((k for k, v in _units().items() if v.get("test")), "2")


def _unit(extra: list[str], lock: bool = True) -> tuple[str, dict]:
    """the unit of a command (devices.json guards); lock: hold its unit flock until this process ends (#376)"""
    n = str(_opt(extra, "--unit", None) or _default_unit())
    if any(n in (k, r.get("serial")) for k, r in _references().items()):
        raise SystemExit(f"{n!r} is a reference monitor (devices.json `reference`, #390): no dev.py unit command touches it, "
                         "--force included; nothing done")
    u = _units().get(n)
    if u is None:
        raise SystemExit(f"unknown unit {n!r}: see scripts/devices.json")
    if _flag(extra, "--dp"):
        if not u.get("connector_dp"):
            raise SystemExit(f"unit {n} has no DP link in scripts/devices.json")
        u = {**u, "_conn": u["connector_dp"], "gdctl": u["gdctl_dp"], "input": "DP", "bus_kind": u.get("bus_kind_dp", "dp-aux")}
    forced = _flag(extra, "--force")        # always consumed, also on a test unit
    if not u.get("test") and not forced:
        raise SystemExit(f"unit {n} is a working screen (devices.json test=false): add --force to touch it")
    global _UNIT_LOG
    _UNIT_LOG = LOGS / f"unit-{u['serial']}.log"    # one file per monitor: dev.py lines + full tool output
    if lock:
        _lock_unit(u)
    import host_dpms
    if msg := host_dpms.wake_for(_conn(u)):       # #397: blanked host = no signal = silent DDC/CI; never a layout change
        log(msg, "INFO" if " dpms On " in msg else "WARN")
    return n, u


def _lock_unit(u: dict) -> None:
    """the unit flock for the rest of this run (#376, scripts/unit_flock.py): every unit command, any tree, the GUI window's jobs.
    Waiters: refused at once by a LONG_CMDS holder, else wait up to the holder's modelled job limit (gui_client.job_limit)."""
    global _UNIT_HELD, _TOOL
    import unit_flock
    if u["serial"] in unit_flock.held_serials():
        _UNIT_HELD = u["serial"]
        return
    if _UNIT_HELD:                          # a second unit in one run: not in serial order, so its wait is bounded like any other
        log(f"unit flock: {u['serial']} taken while {_UNIT_HELD} is held (several units in one run)", "WARN")
    name = _CMD[0] if _CMD else "?"
    _TOOL = f"dev.py-{name}"
    limit = None
    if name not in LONG_CMDS and _CMD:
        try:
            import gui_client
            limit = gui_client.job_limit(_CMD, *gui_client.unit_bus(u))[0]
        except (OSError, ValueError, KeyError, IndexError, TypeError, ImportError) as e:
            log(f"unit flock: no job limit for {' '.join(_CMD)} ({e!r}); waiters use their default", "WARN")
    unit_flock.take(u["serial"], _TOOL, cmd="dev.py " + " ".join(_CMD), limit_s=limit, long=name in LONG_CMDS)
    _UNIT_HELD = u["serial"]


def _conn(u: dict) -> str:
    return u.get("_conn", u["connector"])


def _host_off(u: dict) -> str:
    """'; host display off (...)' for a failure line when the unit's connector is dark (#397), else ''"""
    import host_dpms
    r = host_dpms.off_reason(_conn(u))
    return f"; {r}" if r else ""


BUS_RESCAN_S = 0.25   # one scan of the candidate buses is ~0.1 s; rescan pace while EDID is silent
CONN_TRIES = 3        # EDID reads of the connector's own bus before other buses (~0.5 s worst case, then fallback + WARN)

def _conn_bus(u: dict) -> int | None:
    """The connector's own i2c bus from sysfs (DP AUX child, else the ddc link; NVIDIA has none -> None)."""
    return i2cbus.connector_bus(_conn(u))


def _bus(u: dict, wait_s: float = 0.0) -> int:
    """The bus whose EDID serial is the unit's: the connector's i2c link first, else every display bus
    (NVIDIA has no link). A recable moved units between ports on 2026-11-06 and a flash hit the wrong one."""
    cands = [b] if (b := _conn_bus(u)) is not None else []
    cands += [b for b in i2cbus.list_buses(display_only=True) if b not in cands]
    if i2cbus.reset_rate():
        log("bus rate: gmbus_rate module was left loaded; unloaded (100 kHz)", "WARN")
    conn = cands[0] if cands and cands[0] == _conn_bus(u) else None
    for _ in range(CONN_TRIES if conn is not None else 0):   # one missed EDID read fell through to DP-1 AUX (#76)
        if i2cbus.edid_serial(conn) == u["serial"]:
            return _noted(u, conn)
        time.sleep(BUS_RESCAN_S)
    t0 = time.monotonic()
    while True:
        for b in cands:
            if i2cbus.edid_serial(b) == u["serial"]:
                if conn is not None and b != conn:
                    log(f"bus: {u['serial']} not on its connector bus {conn} after {CONN_TRIES} reads; using bus {b}", "WARN")
                return _noted(u, b)
        if time.monotonic() - t0 >= wait_s:         # wait_s 0 = one scan; >0 = rescan (EDID returns as the scaler boots)
            break
        time.sleep(BUS_RESCAN_S)
    raise SystemExit(f"{u['serial']}: no bus with that EDID serial (unit off, wedged, or cabled elsewhere); "
                     f"use --bus N only after checking which monitor it is")


def _live_bus(u: dict) -> int:
    """For DDC/CI and debug-slave work: the unit's bus whose DDC is live (0x37 ACK or 0x35 answers).
    A unit cabled twice (unit 2: HDMI + DP) has both only on the ACTIVE input's cable; the connector bus may be the idle one."""
    import dbg_link
    c = _conn_bus(u)
    cands = ([c] if c is not None else []) + i2cbus.list_buses(display_only=True)
    mine = [b for b in cands if i2cbus.edid_serial(b) == u["serial"]]
    for b in dict.fromkeys(mine):
        if dbg_link.ddcci_ok(b) or dbg_link.dbg_ok(b):
            return _noted(u, b)
    return _bus(u)


def _noted(u: dict, bus: int) -> int:
    """the unit's bus, told to the unit flock: a dbg_link session on it (this run or a child script) is this unit's (#376)"""
    if _UNIT_HELD == u["serial"]:
        import unit_flock
        unit_flock.note_bus(u["serial"], bus)
    return bus


def check_image_identity(u: dict, img: Path) -> None:
    """Refuse an image built for another unit (a unit-2 image on unit 3 left the wrong EDID serial, #52.11):
    its file-name tag and every AWT<8 digits> string inside it must be this unit's serial."""
    me = u["serial"]
    m = re.match(r"(AWT\d{8})", img.name)
    if m and m.group(1) != me:
        raise SystemExit(f"image {img.name} is tagged for {m.group(1)}, unit is {me}; nothing done")
    found = set(re.findall(rb"AWT\d{8}", img.read_bytes()))
    other = sorted(x.decode() for x in found if x.decode() != me)
    if other:
        raise SystemExit(f"image {img.name} embeds serial(s) {other}, unit is {me}; nothing done")
    if me.encode() not in found:
        raise SystemExit(f"image {img.name} does not embed serial {me} (not built by `dev.py build --unit`?); "
                         f"--any-image to flash it anyway")


def check_image_tree(img: Path, tree: Path, old_ok: bool = False) -> None:
    """#358: the image's commit (<stem>.build.json) must be in `tree`'s HEAD history: scripts older than the image never flash it.
    old_ok (--any-image): an image with no build commit is flashed with a WARN; a commit outside the history is always refused."""
    c = flash_registry.build_commit(img).removesuffix("+dirty")
    head = subprocess.run(["git", "-C", str(tree), "rev-parse", "--short=8", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    if not c and old_ok:
        log(f"flash: image {img.name} has no build commit; tree {tree} at {head} cannot check it (--any-image)", "WARN")
        return
    if not c:
        raise SystemExit(f"image {img.name} has no build commit ({img.stem}.build.json); tree {tree} at {head} cannot check it: "
                         f"--any-image to flash it anyway; nothing done")
    r = subprocess.run(["git", "-C", str(tree), "merge-base", "--is-ancestor", c, "HEAD"], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise SystemExit(f"image {img.name} is built from {c}, which is not in the history of tree {tree} (HEAD {head}): "
                         f"flash it from the tree that built it; nothing done")
    log(f"flash: image commit {c} is in the history of {tree} (HEAD {head})")


def check_gated(img: Path, force: bool) -> None:
    """Flash only gated images: tmp/fw/<stem>.gates.json (scripts/fw_gates.py) with this .bin's SHA-256, complete, no FAIL
    (SKIP allowed). Images archived in build-debris/images/ (byte-identical, already flashed once) pass. force: logged, never silent."""
    sha = hashlib.sha256(img.read_bytes()).hexdigest()
    why = None
    arch = REPO / "build-debris" / "images" / img.name
    if arch.is_file() and hashlib.sha256(arch.read_bytes()).hexdigest() == sha:
        log(f"gates: {img.name} is archived in build-debris/images/ (byte-identical, flashed before)")
        return
    rec = next((r for r in (FW / f"{img.stem}.gates.json", img.with_suffix(".gates.json")) if r.is_file()), None)
    if rec is None:
        why = f"no {img.stem}.gates.json (run scripts/fw_gates.py on it)"
    else:
        try:
            d = json.loads(rec.read_text())
            gates = d["gates"]
            failed = sorted(k for k, v in gates.items() if v.get("result") == "FAIL")
            if d.get("sha256") != sha:
                why = f"{rec.name} is for another build (SHA-256 mismatch: image changed after the gates ran)"
            elif failed:
                why = f"{rec.name}: gate(s) FAILED: {', '.join(failed)}"
            elif not d.get("complete"):
                why = f"{rec.name} is partial (fw_gates --only); run the full gate set"
            else:
                skipped = sorted(k for k, v in gates.items() if v.get("result") == "SKIP")
                log(f"gates: {img.name} passed {len(gates) - len(skipped)} gate(s) at {d.get('date')}, {len(skipped)} SKIP"
                    + (f" ({', '.join(skipped)})" if skipped else ""))
                return
        except (OSError, ValueError, KeyError, AttributeError) as e:
            why = f"{rec.name} unreadable ({e})"
    if force:
        log(f"gates: UNGATED IMAGE FLASHED ON PURPOSE (--force-ungated): {img.name}: {why}", "ALERT")
        return
    raise SystemExit(f"flash refused: {img.name}: {why}; --force-ungated to flash it anyway; nothing done")


def _firmware_edid_sector(img: Path) -> int:
    """Return the one sector containing the three served EDID code tables.

    Importing the offline builder keeps this check identical to the one used
    to produce the per-monitor sector.  It runs before any hardware is touched.
    """
    from build_fw_edid_sector import edid_offsets
    offsets = edid_offsets(img.read_bytes())
    return (offsets[0] // 4096) * 4096


def _build_unit_edid_sector(u: dict, img: Path) -> tuple[int, Path, Path, int]:
    """Validate a shared image and emit (address, patched, expected, rc)."""
    sector_addr = _firmware_edid_sector(img)
    edid_dir = FW / "edid"
    stem = img.name.removesuffix(".bin")
    patched = edid_dir / f"{u['serial']}-{stem}-sector.bin"
    expected = edid_dir / f"{stem}-shared-sector.bin"
    rc = _py("build_fw_edid_sector.py", "--image", img, "--serial", u["serial"],
             "--out", patched, "--expect-out", expected)
    return sector_addr, patched, expected, rc


def _record_unit_edid(u: dict, img: Path, sector_addr: int, patched: Path) -> None:
    """Record the verified post-deployment sector in both state manifests."""
    flash_registry.update(u["serial"], edid_serial=u["serial"], shared_firmware=str(img))
    try:
        import flash_state
        manifest = flash_state.manifest_path(u["serial"])
        fs = flash_state.FlashState.load(manifest, u["serial"], lambda s: log(s, "WARN"))
        if fs is not None:
            fs.sectors[sector_addr // 4096] = flash_state.sha(patched.read_bytes())
            fs.save(source=f"{fs.source}+per-monitor-edid")
    except (OSError, ValueError) as e:
        log(f"deploy: could not update flash-state EDID sector ({e}); next flash will drift-check it", "WARN")


TAIL_POLL_S = 0.2       # spool tail: output latency only; the child's exit ends it (no limit: a full byte flash runs minutes)


def _tail_until_exit(p, spool: Path):
    """lines of the detached child's spool file as they appear, until it exits"""
    with spool.open(encoding="utf-8", errors="replace") as fh:
        buf = ""
        while True:
            done = p.poll() is not None
            buf += fh.read()
            *full, buf = buf.split("\n")
            for line in full:
                yield line + "\n"
            if done:
                if buf:
                    yield buf + "\n"
                return
            try:
                p.wait(TAIL_POLL_S)
            except subprocess.TimeoutExpired:
                pass


_ANSI = re.compile(r"\x1b\[[0-9;]*m")      # class colours of the sync log: never into a log file


# Child stop after dev.py is told to stop: the default SIGTERM action ends it after its current ioctl (one NVIDIA message 25 ms + the
# #406 pause 20 ms) and the exit, x1.25 ~ 0.1 s. Expiry: KILL, logged.
CHILD_STOP_S = 0.1


def _stop_child(p, script: str) -> None:
    t0 = time.monotonic()
    p.terminate()
    try:
        p.wait(CHILD_STOP_S)
        log(f"{script}: stopped (SIGTERM) after {time.monotonic() - t0:.2f} s; dev.py's cleanup (debug link off) runs next", "WARN")
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        log(f"{script}: no exit {CHILD_STOP_S} s after SIGTERM (limit), {time.monotonic() - t0:.2f} s elapsed: killed", "WARN")


def _on_sigterm(signum, _frame):
    """SIGTERM (a job limit in the GUI worker, #404) -> SystemExit: every finally runs (dbg_link.linked turns the link off).
    One time only: a second TERM during the cleanup is ignored; the worker's KILL after its grace is the backstop."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    log("SIGTERM: stopping; cleanup (child, debug link off) runs now", "WARN")
    raise SystemExit(128 + signum)


def _held_fds() -> tuple[int, ...]:
    """unit flock fds a child inherits (#376): it re-enters the flock, and keeps the unit held if dev.py dies first"""
    import unit_flock
    return unit_flock.pass_fds()


def _py(script: str, *args, env: dict | None = None, shield: bool = False) -> int:
    """shield: SIGINT/SIGTERM/SIGHUP are forwarded to the child once (it stops at a safe point) and dev.py keeps draining
    its output; otherwise dev.py would die first and its finally (fast_bus unload) would reload the bus mid-flash."""
    cmd = [sys.executable, str(REPO / "scripts" / script), *map(str, args)]
    log("run: " + " ".join(cmd[1:]))
    full_env = {**os.environ, "AWTO_VIA_DEV": "1", **({"AWTO_TTY": "1"} if sys.stdout.isatty() else {}), **(env or {})}   # the child's stdout is a pipe: sync_classes.use_colour()
    sigs = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP) if shield else ()
    old, p, fwd = {}, None, []

    def on_sig(signum, _frame):
        fwd.append(signum)
        if p is not None and len(fwd) == 1:  # once: the child stops at its next safe point
            p.send_signal(signal.SIGTERM)

    def out(line: str) -> None:
        if line.strip() and not _ISO_START.match(line):     # tool lines without their own date get one (display rule)
            line = f"{_stamp()}  {line}"
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except (OSError, ValueError):    # the shell that ran dev.py is gone: keep the flash going, the logs still fill
            pass

    for s in sigs:
        old[s] = signal.signal(s, on_sig)
    try:
        if shield:      # own session + file output: a group SIGKILL (agent teardown) or dev.py's death can't stop a flash (#156)
            spool = REPO / "tmp" / "logs" / f"{Path(script).stem}.shield.out"
            with spool.open("w", encoding="utf-8") as so:      # the child inherits the unit flock fd: dev.py's death keeps the unit held
                p = subprocess.Popen(cmd, cwd=REPO, env={**full_env, "PYTHONUNBUFFERED": "1"}, stdout=so,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, pass_fds=_held_fds())
            lines = _tail_until_exit(p, spool)
        else:
            p = subprocess.Popen(cmd, cwd=REPO, env={**full_env, "PYTHONUNBUFFERED": "1"},
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, pass_fds=_held_fds())
            lines = p.stdout
        with contextlib.ExitStack() as stack:   # tee the tool's output into the unit log, line by line
            def tee_fail(e: OSError) -> None:
                out(f"{_stamp()}  WARN  [dev.py] unit log {_UNIT_LOG} not written ({e!r}); tee stopped, the run goes on\n")
            fh = None
            if _UNIT_LOG is not None:
                try:
                    fh = stack.enter_context(_UNIT_LOG.open("a", encoding="utf-8"))
                except OSError as e:
                    tee_fail(e)
            for line in lines:              # always drained to the end: leaving early (ENOSPC on the tee) would run fast_bus's
                out(line)                   # restore while the child is still in ISP (#96)
                if shield and _UNIT_HELD and line.strip():     # flash progress into the unit's event file: the GUI's progress panel
                    import unit_flock
                    unit_flock.event(_UNIT_HELD, "out", _ANSI.sub("", line), tool=_TOOL)
                if fh is not None:
                    try:
                        fh.write(f"{_stamp()}  {script}: {_ANSI.sub('', line)}")
                        fh.flush()
                    except OSError as e:
                        fh = None
                        tee_fail(e)
        rc = p.wait()
    except BaseException:                   # SIGTERM (SystemExit) / Ctrl-C mid-run: the script stops before the caller's finally (link off) runs
        if p is not None and not shield and p.poll() is None:
            _stop_child(p, script)
        raise
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    if fwd:
        log(f"{script}: {len(fwd)} stop signal(s) during the run, forwarded; child finished at a safe point (rc={rc})", "WARN")
    log(f"rc={rc}: {script}", "INFO" if rc == 0 else "ERROR")
    return rc


def _flashed(u: dict) -> dict:
    """The unit's shared flash record (scripts/flash_registry.py, docs/flash-record.md): tag, image, map, ..."""
    return flash_registry.current(u["serial"])


@command("build firmware (the only build entry; engine scripts/fwimage.py): FRC + rotation by default; frozen to tmp/fw/<serial>-<tag>-be.{bin,map,sync.tsv,settings_table.py}; tag = <commit>[+][-freeze|-nofrc][-audio-test] unless --tag",
         args="[--unit N | --serial S] [--tree DIR] [--layout dev|release] [--freeze | --no-frc] [--audio-test] [-D NAME[=VAL] ...] [--extra-fw DIR] [--tag T] [--force] [--bin DIR --src DIR --level N --expect STAMP --flags F --fw-args A]",
         kind="action")
def cmd_build(extra: list[str]) -> int:
    serial = _opt(extra, "--serial")
    n, u = (0, {"serial": serial}) if serial else _unit(extra, lock=False)     # offline: no unit flock
    freeze, nofrc = _flag(extra, "--freeze"), _flag(extra, "--no-frc")   # FRC + rotation are the default (#165)
    if freeze and nofrc:
        raise SystemExit("build: --freeze needs the frame buffer, --no-frc removes it; nothing done")
    audio_test = _flag(extra, "--audio-test")
    defs = ["_AWTO_FREEZE=_ON"] if freeze else ["_AWTO_FRC=_OFF"] if nofrc else []
    opt = "-freeze" if freeze else "-nofrc" if nofrc else ""
    if audio_test:
        defs.append("_AWTO_AUDIO_TEST")
    defs += [extra[i + 1] for i, x in enumerate(extra) if x == "-D" and i + 1 < len(extra)]
    tree = Path(_opt(extra, "--tree") or REPO)
    extra_fw = _opt(extra, "--extra-fw") or os.environ.get("AWTO_EXTRA_FW", "")    # extra source root + app hooks (docs/extra-apps.md)
    if extra_fw and not Path(extra_fw).is_dir():
        raise SystemExit(f"build: --extra-fw {extra_fw!r} is not a directory; nothing done")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=tree, capture_output=True, text=True, check=False).stdout.strip()
    dirty = "+" if subprocess.run(["git", "diff", "--quiet"], cwd=tree, check=False).returncode else ""
    layout = _opt(extra, "--layout") or "dev"                          # dev = spread + slots (small edits), release = fewest banks (docs/flash-layout.md)
    if layout not in ("dev", "release"):
        raise SystemExit(f"build: --layout takes dev or release, got {layout!r}; nothing done")
    disk_guard.prune_fw(FW)                                            # after the argument checks: a bad call never waits for the guard
    disk_guard.require_free("build", disk_guard.BUILD_FREE_MB)
    import build_guard
    build_guard.acquire(tree)                                          # one build at a time, memory check (#316)
    opt += "-rel" if layout == "release" else ""
    tag = _opt(extra, "--tag") or f"{commit}{dirty}{opt}{'-audio-test' if audio_test else ''}"
    args = ["--tree", str(tree), "--serial", u["serial"], "--tag", tag, *[x for d in defs for x in ("-D", d)],
            *(["--extra-fw", extra_fw] if extra_fw else [])]
    fwa = [f"--layout-mode {layout}"]
    for x in [x for x in extra if x.startswith("--fw-args=")]:      # a value that starts with -- (extra fw_build args)
        extra.remove(x)
        fwa.append(x.split("=", 1)[1])
    if isinstance(_opt(extra, "--fw-args"), str):
        fwa.append(_opt(extra, "--fw-args"))
    args += ["--fw-args", " ".join(fwa)]
    for o in ("--bin", "--src", "--level", "--expect", "--flags"):     # compiler A/B and layout experiments (fwimage.py options)
        v = _opt(extra, o)
        if isinstance(v, str):
            args += [o, v]
    import fwimage
    rc = fwimage.main(args)
    build_guard.release()                                            # the lock covers the build only; a gate's tests build variants next
    if rc:
        return rc
    name = f"{u['serial']}-{tag}-be"
    (FW / f"{u['serial']}-last.txt").write_text(name)
    global LAST_BUILD
    LAST_BUILD = FW / name
    log(f"image tmp/fw/{name}.bin (unit {n}{', freeze' if freeze else ', no FRC' if nofrc else ''}"
        f"{', internal audio test' if audio_test else ''})", "ALERT")
    return 0


@command("graph the per-build size history (tmp/size/size-history.tsv, written by every build; docs/size-log.md) to tmp/size/size-graph.{png,html}; "
         "default = main's first-parent commits + the newest dirty builds; --backfill adds archived images first",
         args="[--backfill] [--serial S] [--variant V | --all] [--branch B] [--dirty N] [--out DIR]", kind="action")
def cmd_size_graph(extra: list[str]) -> int:
    import size_log
    return size_log.graph_main(extra, say=log)


@command("DW8051 rules sweep report of the tree's last build (awto-dan dw8051-rules.md, #361): constexpr, isr_shared, single-bit tests, _PARM_n, "
         "ISR banked calls, recursion, #360 guard sites (--profile: per-site calls + no-op fraction from fw_profile)",
         args="[--image tmp/fw/<stem>] [--profile]", kind="action")
def cmd_rules_report(extra: list[str]) -> int:
    import dw8051_sweep
    return dw8051_sweep.main(extra, say=log)


LAYOUT_PID = TMP / "desk_layout_watch.pid"


def _layout_watch() -> None:
    """Keep scripts/desk_layout.py watch running (one per session): a unit reboot re-plugs its monitor and mutter
    then falls back to a row with DP-1 on; the watcher restores Dan's layout for the monitors present (#78).
    OFF unless AWTO_LAYOUT_WATCH=1 (Dan 2026-11-13: it reverted his own one-row layout 4x; DP-1 is now disabled
    in unit 2's firmware, #81, so the fallback it guarded against no longer happens)."""
    if os.environ.get("AWTO_LAYOUT_WATCH") != "1":
        return
    try:
        pid = int(LAYOUT_PID.read_text())
        os.kill(pid, 0)
        if "desk_layout.py" in Path(f"/proc/{pid}/cmdline").read_text(errors="replace"):
            return
    except (OSError, ValueError):
        pass
    out = (LOGS / "desk_layout_watch.out").open("a")
    pr = subprocess.Popen([sys.executable, str(REPO / "scripts/desk_layout.py"), "watch"], stdout=out, stderr=out,
                          stdin=subprocess.DEVNULL, start_new_session=True)
    LAYOUT_PID.write_text(str(pr.pid))
    log(f"layout watcher started (pid {pr.pid}, tmp/logs/desk_layout.log)")


def _settings_snapshot(u: dict, bus: int, img: Path):
    """Stored settings of the running image by name -> tmp/settings/<serial>-<stamp>.json (awto-ddc#219); only the parts whose
    layout differs from `img`'s (#404). None when there is no running image to ask (a failure only warns: the flash goes on)."""
    if u.get("test"):
        log("flash: test unit: settings snapshot/restore skipped (devices.json 'settings' re-applied after the flash)")
        return None
    cur = _flashed(u)
    m = cur.get("map")
    if not m:
        log("flash: no settings snapshot (no map for the image on the unit)", "WARN")
        return None
    out = REPO / "tmp/settings" / f"{u['serial']}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    tbl = cur.get("settings_table_py")
    rc = _py("settings_keep.py", "snapshot", "--bus", str(bus), "--serial", u["serial"], "--map", str(m),
             *(["--table", str(tbl)] if tbl else []), "--new-table", str(img.with_name(img.stem + ".settings_table.py")),
             "--out", str(out))
    if rc:
        log("flash: settings snapshot failed; stored settings are not protected against a registry change in this flash", "WARN")
        return None
    return out


def _flash_prepare(u: dict, bus: int, m=None) -> bool:
    """test cmd AWTO_TC_FLASH_PREP on the running image (#404); a failure only warns: the flash goes on. m: the running image's map
    (default: the flash record's). True = sent (the LED may show 'flash in progress' until the next boot)"""
    m = m or _flashed(u).get("map")
    if not m:
        log("flash: no prepare command (no map for the image on the unit): pending settings may be lost", "WARN")
        return False
    if _py("settings_keep.py", "prepare", "--bus", str(bus), "--serial", u["serial"], "--map", str(m)):
        log("flash: prepare failed (tmp/logs/settings_keep.log): pending settings may be lost, LED not set", "WARN")
    return True


FLASH_RC_NO_ISP = (2, 3)        # rtd_flash_image returned before the MCU was halted: no exit reset (later rcs reset or hold in ISP)


def _flash_led_back(u: dict, bus: int, why: str) -> None:
    """after the prepare command, the flash stopped before ISP: an MCU reset (dev.py reset path) sets the LED for the system state again"""
    log(f"flash: stopped before ISP ({why}); LED shows 'flash in progress': resetting the unit (#404)", "WARN")
    rc = _py("rtd_reset.py", bus, "--serial", u["serial"])
    log("flash: unit reset, LED set by the system state at boot" if rc == 0 else
        f"flash: reset failed (rc {rc}, tmp/logs/rtd_reset.log): LED stays 'flash in progress' until the next state change", "WARN" if rc else "INFO")


def _settings_restore(u: dict, bus: int, snap, m: Path, tbl: Path | None) -> None:
    rc = _py("settings_keep.py", "restore", "--bus", str(bus), "--serial", u["serial"], "--map", str(m),
             *(["--table", str(tbl)] if tbl else []), "--snapshot", str(snap))
    if rc:
        log(f"flash: settings restore incomplete (rc {rc}); snapshot {snap} kept: settings_keep.py restore --snapshot {snap}", "WARN")


FLASH_REASONS = ("video-refused", "video-failed", "rescue", "dan-asked")


def _flash_reason(extra: list[str], who: str) -> str:
    """--reason R (removed from extra), R in FLASH_REASONS; else refused before anything runs (CLAUDE.md 'Flash over video every time')"""
    r = _opt(extra, "--reason")
    if r in FLASH_REASONS:
        return r
    got = "missing" if r is None else repr(r)
    raise SystemExit(
        f"{who}: I2C flash needs --reason {{{'|'.join(FLASH_REASONS)}}} ({got}); nothing done. "
        f"Rule 'Flash over video every time' (CLAUDE.md): use ./dev.py video-flash; I2C only when video-flash refuses the image, "
        f"a video run and its retry failed, rescue (no picture), or Dan asks.")


@command("flash an image to a unit over ISP (default: last build); incremental by the on-device manifest (docs/flash-registry.md); GMBUS fallback auto-reset",
         args="--reason video-refused|video-failed|rescue|dan-asked [--unit N] [--full] [--any-image] [--force-ungated] [--banks 14] [--truth-check] [--slow-ddc] "
              "[--verify crc|readback] [--write-mode byte|burst] [--aux-fast auto|off] [--max-min M] [image.bin]", kind="action")
def cmd_flash(extra: list[str]) -> int:
    """the ONE flash implementation (also deploy / recover); holds the unit flock (long: waiters refused) for the whole run, the
    shielded rtd_flash_image child inherits it (#376)"""
    reason = _flash_reason(extra, "flash")
    _layout_watch()
    log(f"flash: I2C flash reason: {reason}")
    _n, u = _unit(extra)
    full = _flag(extra, "--full")
    verify = _opt(extra, "--verify", "crc")
    aux_fast = _opt(extra, "--aux-fast", "auto")     # DP-AUX fast page path (#254); off = the old 0x4A burst path
    wmode = _opt(extra, "--write-mode")     # default: devices.json write_mode (burst if unset); failed pages redone in byte
    max_min = _opt(extra, "--max-min", str(FLASH_BUDGET_MIN))
    try:
        max_min = f"{float(max_min):g}"
    except ValueError:
        raise SystemExit(f"--max-min needs minutes, got {max_min!r}; nothing done") from None
    bus = _opt(extra, "--bus")              # recover: bus proven by its own relay cycle (EDID silent while held)
    any_image = _flag(extra, "--any-image")
    ungated = _flag(extra, "--force-ungated")
    slow_ddc = _flag(extra, "--slow-ddc")      # keep the DDC at 100 kHz; default = i2cbus.FAST_KHZ around ISP (Dan 2026-12-09, #433)
    epol = _opt(extra, "--erase-policy")      # block64 (default in rtd_flash_image) | sector, #393
    passthru = [*(["--erase-policy", epol] if isinstance(epol, str) else [])] + [f for f in ("--blank-check", "--latency-probe", "--truth-check") if _flag(extra, f)]    # #380
    banks = _opt(extra, "--banks")          # #403: e.g. 14 = the video-flash engine bank; the rest goes by `video-flash image`
    if banks is True:
        raise SystemExit("flash: --banks needs a list (e.g. 14); nothing done")
    passthru += ["--banks", banks] if banks else []
    extra = _image_arg(extra)
    if extra:
        img = Path(extra[0])
        tag = img.name.removesuffix(".bin")
    else:
        tag = (FW / f"{u['serial']}-last.txt").read_text().strip()
        img = FW / f"{tag}.bin"
    if not any_image:
        check_image_identity(u, img)
    check_image_tree(img, REPO, any_image)  # #358: the tree running this flash must contain the image's commit
    check_gated(img, ungated)
    disk_guard.require_free("flash")        # before the flash-state file is touched (#77)
    identity = None
    if bus:
        identity = "dev.py caller: bus resolved for this unit before the flash (or by its own relay cycle)"
        log(f"flash: bus {bus} given by caller ({identity}); rtd_flash_image checks the EDID serial, silent EDID accepted")
    bus = int(bus or _bus(u))
    _debug_link_off(bus)                    # before the DDC/CI snapshot, alert and warning screen; refuses with nothing changed
    keep = _settings_snapshot(u, bus, img)  # #219: stored settings by name, restored after the flash if a registry change reset them
    kind = i2cbus.bus_kind(bus, u.get("bus_kind"))
    wmode = wmode if isinstance(wmode, str) else u.get("write_mode", "burst")
    if kind == "dp-aux" and wmode == "byte":
        log(f"flash: byte mode on DP AUX bus {bus} is ~90 s per sector (#177): using burst", "WARN")
        wmode = "burst"
    log(f"flash: bus {bus} kind {kind}, write mode {wmode}, budget {max_min} min (checked before the first erase)")
    _flash_warn(bus, _flashed(u).get("image"))
    prepared = _flash_prepare(u, bus)       # #404: pending NVRAM saved, LED off; the last firmware call before ISP
    # #52.12: from here the flash holds an unknown mix; the old tag/map must not be used by dbg/osd/health.
    # tag "" -> _fwmap/_diag find nothing; image stays so `recover` can retry it.
    try:
        before = flash_registry.snapshot(u["serial"])
        flash_registry.invalidate(u["serial"], img, tag)
    except BaseException:
        if prepared:
            _flash_led_back(u, bus, "flash record error")
        raise
    args = [bus, img, "--serial", u["serial"], "--write", "--no-backup",
            *([] if u.get("relay") else ["--per-sector"]),   # no relay: per sector, boot/common last (#71)
            "--max-min", max_min, *(["--bus-kind", kind] if kind != "unknown" else []),
            *(["--read-chunk", "256"] if not i2cbus.adapter_name(bus).startswith("i915") else []),
            "--tag", tag, "--verify", verify, "--write-mode", wmode, "--aux-fast", aux_fast, *(["--full"] if full else []), *passthru,
            *(["--identity", identity] if identity else [])]
    # rc 5 = read gate refused before any erase: 1 MHz ISP reads corrupt in the low-power state (unit 3, D1
    # NOSIGNAL -> POWER_OFF, #71). rtd_flash_image's exit reset reboots the unit at full clock: retry 1 MHz once, then 100 kHz
    FLASH_RC_INCOMPLETE = 10                # rtd_flash_image.RC_INCOMPLETE
    FLASH_RC_NOTHING_ERASED = (2, 3, 4, 5, 8)   # rtd_flash_image: bad image / no ISP / JEDEC / read gate / budget
    for attempt in (1, 2, 3):
        with (contextlib.nullcontext(100) if attempt == 3 or slow_ddc else i2cbus.fast_bus(bus)) as khz:  # fast only around ISP
            log(f"flash: bus {bus} at {khz} kHz" + (f" (attempt {attempt})" if attempt > 1 else ""))
            os.environ["AWTO_FLASH_IFACE"] = f"{kind} {khz} KHZ {wmode}".upper().replace("_", "-")   # row 2 of the warning screen: bus type, ISP speed, write mode
            rc = _py("rtd_flash_image.py", *args, shield=True)
        if rc == FLASH_RC_INCOMPLETE and attempt == 1:     # #167: MCU held in ISP on a partial image; a fresh ISP session recovers
            log("flash: image incomplete, MCU held in ISP; rerun once in a fresh ISP session", "WARN")
            if not identity:                    # EDID is silent while the MCU is halted; attempt 1 proved this bus
                args += ["--identity", f"dev.py: EDID serial {u['serial']} checked on bus {bus} by attempt 1; MCU held in ISP since"]
            continue
        if rc != 5 or (attempt == 2 and khz <= 100):
            break
        log(f"flash: read path unstable at {khz} kHz, nothing erased; "
            + ("retry after the reset reboot" if attempt == 1 else "retry at 100 kHz"), "WARN")
        if attempt == 1 and not identity:
            _bus(u, wait_s=RECOVER_BUS_WAIT_S)     # EDID back = rebooted (and the same unit)
    if rc in FLASH_RC_NOTHING_ERASED and before is not None:      # refused before any erase: the flash still holds the old image (#380)
        flash_registry.restore(u["serial"], before)
    if prepared and rc in FLASH_RC_NO_ISP:
        _flash_led_back(u, bus, f"rtd_flash_image rc {rc}")
    if rc and not _log_unit_state(u, bus, img, rc):
        _host_time_now(_n)  # #358: a failed flash that reset the unit (not one held in ISP on a mixed image)
    if rc == 0 and banks and before is not None:
        flash_registry.restore(u["serial"], before)     # partial: the unit still runs the recorded image elsewhere; adopt after the rest
        log(f"flash: --banks {banks} of {img.name} written; record kept at {before.get('tag')} (mixed until `video-flash image` + "
            f"`flash-record adopt`)", "WARN")
        _host_time_now(_n)
        return rc
    if rc == 0:
        rec = flash_registry.record(u["serial"], img)
        log(f"flash: recorded {rec['tag']} ({rec['sha256'][:12]}) in the shared flash record")
        if _py("fw_archive.py", img):      # every flashed image kept in build-debris/images; failure doesn't fail the flash
            log(f"flash: fw_archive.py failed for {img} (see tmp/logs/fw_archive.log)")
        rec_now = _flashed(u)
        if keep and rec_now.get("map"):
            _settings_restore(u, bus, keep, rec_now["map"], rec_now.get("settings_table_py"))
        _unit_settings(u, bus, rec_now["map"])
        _host_time_now(_n)
        _flash_synclog(u)
    return rc


def _debug_link_off(bus: int) -> None:
    """#96: a debug link left on (0x35 owns the DDC) silences DDC/CI for the flash's snapshot / alert / screen / unit settings;
    turned off before the flash, SystemExit (nothing changed) if it stays on. Silent 0x35 (default, blank flash, ISP-held): no-op."""
    import dbg_link
    try:
        if not dbg_link.dbg_ok(bus):
            return
    except i2cbus.NoHardware:               # test run without --hw: no bus, no link
        return
    log(f"flash: debug link is on (0x35 answers on bus {bus}); turning it off before the flash", "WARN")
    if not dbg_link.off(bus):
        raise SystemExit(f"flash: debug link on bus {bus} did not turn off (tmp/logs/dbg_link.log); nothing done")


HOST_TIME_WAIT_S = 5    # unit answers DDC/CI ~1.5 s after its reset; 5 s = the repo's monitor-wait limit; expiry: one log line


def _host_time_now(n: str) -> None:
    """after a flash / reset: the fw clock restarted, so one host-time send to that unit only (#157); failure never fails the caller.
    Runs inside this dev.py's unit flock (re-entered)."""
    if _py("host_time.py", "--unit", n, "--once", "--wait", HOST_TIME_WAIT_S):
        u = _units().get(n)
        log(f"host time: unit {n} not synced after the reset (tmp/logs/host_time.log); the service sends next period"
            + (_host_off(u) if u else ""), "WARN")


# host time lands ~60 ms before ACTIVE (sync log, unit 3 2026-12-12) and one read takes seconds: a 2nd read has the picture rows
FLASH_SYNCLOG_READS = 2


def _flash_synclog(u: dict) -> None:
    """#468: after an install, the new boot's sync log (ring read over the debug link, as `dev.py synclog`; nothing written to the
    unit's memory) -> <main checkout>/tmp/logs/units/<serial>-boot-<stamp>-<tag>.log + its boot stages. Never fails the caller."""
    import unit_log
    rec = _flashed(u)
    if not rec.get("map"):
        log(f"flash: no map in the flash record of {u['serial']}: boot sync log not saved", "WARN")
        return
    out = unit_log.LOGDIR / f"{u['serial']}-boot-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{rec.get('tag') or 'untagged'}.log"
    try:
        b = _live_bus(u)
        for _k in range(FLASH_SYNCLOG_READS):
            rc = _dbg_py(b, "sync_log.py", b, "--serial", u["serial"], "--map", rec["map"], "--save", out)
            if rc == 0 and "sync DONE" in out.read_text():
                break
    except (SystemExit, OSError, i2cbus.NoHardware) as e:
        log(f"flash: boot sync log not read ({e}); the flash stands", "WARN")
        return
    if not out.exists():
        log(f"flash: boot sync log read failed (rc {rc}, tmp/logs/sync_log.log); the flash stands", "WARN")
        return
    if rc:       # #504: rc 4 = the ring kept changing during the last read (rows may be out of order); the file is saved as read
        log(f"flash: boot sync log last read rc {rc} (tmp/logs/sync_log.log): the saved rows may be out of order", "WARN")
    _flash_synclog_hold(u, b, rec, out)
    log(f"flash: boot sync log saved: {out}" + ("" if "sync DONE" in out.read_text() else " (no sync DONE row yet: picture not up)"))
    _py("sync_log.py", "--stages", out)
    _py("sync_log.py", "--check-times", out)       # #494: a stated duration that disagrees with its stamps is printed (never fails the flash)


# the 30 s console hold of a boot after a flash closes with a log row (E0 0D): read again once it is due (#501).
# Wait = hold left by the ring's newest row; + read slack for the ring read (2 s: ~1 s per read, unit 3 2026-12-13); one retry
FLASH_HOLD_READ_SLACK_S = 2.0


def _flash_synclog_hold(u: dict, b: int, rec: dict, out: Path) -> None:
    import sync_log
    for _k in range(2):
        wait = sync_log.hold_wait_s(out.read_text())
        if wait is None:
            return
        log(f"flash: console hold closes in {wait:.0f} s; sync log read again then (#501)")
        time.sleep(wait + FLASH_HOLD_READ_SLACK_S)
        if _dbg_py(b, "sync_log.py", b, "--serial", u["serial"], "--map", rec["map"], "--save", out, keep_console=True):
            return
    if sync_log.hold_wait_s(out.read_text()) is not None:
        log(f"flash: console hold close row not in the saved log {out}", "WARN")


def _flash_warn(bus: int, running: str | None) -> None:
    """Before the ISP session: 1 s alert tone (finished before the MCU is halted, #229), then the warning screen from the running firmware (#232).
    Old firmware: both are logged and skipped, the flash goes on. running = the recorded image (host text only for its screen layout)."""
    _py("alert.py", "--bus", str(bus))         # Dan 2026-12-02: always plays (mute does not apply), no wait: the 1 s tone runs while the screen draws
    _py("flash_screen.py", "show", "--bus", str(bus), *(["--image", running] if running else []))


def _unit_settings(u: dict, bus: int, m: Path) -> None:
    """Settings this unit always has (devices.json `settings`, e.g. unit 3: disp_rotate 180, its panel is mounted turned): set after every flash,
    whatever the snapshot restore did, over DDC/CI (back before the debug link is). Other units keep the registry defaults."""
    import ddcutil_run
    for name, value in (u.get("settings") or {}).items():       # only rows that differ: an unchanged write still re-runs its apply
        got = ddcutil_run.ensure_row(bus, name, str(value))
        msg = {"same": "already set, not sent", "set": "set"}.get(got, f"FAILED (set it by hand){_host_off(u)}")
        log(f"flash: unit setting {name} = {value}: {msg}", "INFO" if got else "WARN")


# whole-flash budget (rtd_flash_image --max-min), projected from a timed dry page BEFORE the first erase; over = refuse
# with the unit unchanged, so a low value costs a rerun, never a unit. Never stops a run once writing (#177)
FLASH_BUDGET_MIN = 40   # Dan 2026-12-02: NVIDIA I2C-over-AUX full flash projects 37 min (#380)


def _log_unit_state(u: dict, bus: int, img: Path, rc: int) -> bool:
    """After a failed flash: what the unit holds, from the manifest (rtd_flash_image never resets onto a mixed image, #177).
    True = held in ISP on a mixed image (no reset, no host time)."""
    import flash_state
    st = flash_state.FlashState.load(flash_state.manifest_path(u["serial"]), u["serial"], lambda _m: None)
    if st is not None and st.source in ("write-in-progress", "write-failed"):
        log(f"flash rc={rc}: {u['serial']} holds a MIXED image ({st.image}); the scaler is HALTED in ISP (no reset sent). "
            f"Continue: ./dev.py flash --reason rescue --unit <n> --bus {bus} {img}. Do not power-cycle: it boots the mix "
            f"(over DP that kills the bus; then recover over an HDMI DDC cable)", "FATAL")
        return True
    if rc == 8:
        log(f"flash rc=8: refused by the time budget before any erase; {u['serial']} unchanged and reset (old image)", "WARN")
    return False


@command("deploy one shared firmware image, then separately program this monitor's unique EDID tables",
         args="--reason video-refused|video-failed|rescue|dan-asked [--unit N] [--force] [--force-ungated] [--full] [--verify crc|readback] [--write-mode byte|burst] image.bin",
         kind="action")
def cmd_deploy(extra: list[str]) -> int:
    """Safe production deployment: common firmware first, per-unit EDID second.

    ``build --unit`` still makes useful test images, but it is not the
    multi-monitor deployment procedure.  Deployment deliberately accepts a
    shared image regardless of the serial compiled into its EDID tables, then
    replaces only the EDID-table sector for the selected physical monitor.
    """
    reason = _flash_reason(extra, "deploy")
    n, u = _unit(extra)
    full = _flag(extra, "--full")
    verify = _opt(extra, "--verify", "crc")
    wmode = _opt(extra, "--write-mode")     # None: devices.json write_mode (cmd_flash)
    ungated = _flag(extra, "--force-ungated")
    image_args = _image_arg(extra)
    if not image_args:
        raise SystemExit("deploy: give the shared firmware image explicitly; nothing done")
    img = Path(image_args[0])
    check_gated(img, ungated)       # before the EDID step and any hardware; cmd_flash re-checks (same result)

    # Validate the image and generate both sides of the sector guard before
    # resolving/touching a monitor.
    sector_addr, patched, expected, rc = _build_unit_edid_sector(u, img)
    if rc:
        return rc

    # Resolve identity while the unit still has its own EDID.  The shared
    # image may temporarily expose its build serial until the sector step.
    bus = _bus(u)
    flash_args = ["--unit", n, "--bus", str(bus), "--any-image", "--reason", reason,
                  "--verify", verify, *(["--write-mode", wmode] if isinstance(wmode, str) else []),
                  *(["--full"] if full else []),
                  *(["--force"] if not u.get("test") else []), *(["--force-ungated"] if ungated else []), str(img)]
    rc = cmd_flash(flash_args)
    if rc:
        log(f"deploy: shared firmware failed (rc={rc}); EDID was not programmed", "ERROR")
        return rc

    log(f"deploy: shared image verified; programming {u['serial']} EDID in sector 0x{sector_addr:x}")
    rc = _py("rtd_flash_sector.py", bus, hex(sector_addr), patched,
             "--expect-current", expected, "--write", shield=True)
    _host_time_now(n)                       # the sector write ends with an ISP reset (#358)
    if rc:
        log("deploy: FIRMWARE IS PRESENT BUT PER-MONITOR EDID FAILED; retry deploy on this same bus", "FATAL")
        return rc

    _record_unit_edid(u, img, sector_addr, patched)
    log(f"deploy complete: unit {n}, shared image {img.name}, EDID {u['serial']}", "ALERT")
    return 0


@command("program only this monitor's EDID tables from a shared firmware image (deploy recovery)",
         args="[--unit N] [--force] [--bus N] image.bin", kind="action")
def cmd_edid(extra: list[str]) -> int:
    """Program the per-monitor EDID sector without reflashing common firmware."""
    n, u = _unit(extra)
    given_bus = _opt(extra, "--bus")
    image_args = _image_arg(extra)
    if not image_args:
        raise SystemExit("edid: give the shared firmware image explicitly; nothing done")
    if given_bus is True:
        raise SystemExit("edid: --bus needs a value; nothing done")
    img = Path(image_args[0])
    sector_addr, patched, expected, rc = _build_unit_edid_sector(u, img)
    if rc:
        return rc
    bus = int(given_bus) if given_bus is not None else _bus(u)
    if given_bus is not None:
        log(f"edid: using caller-proven physical bus {bus} for unit {n}", "WARN")
    rc = _py("rtd_flash_sector.py", bus, hex(sector_addr), patched,
             "--expect-current", expected, "--write", shield=True)
    _host_time_now(n)                       # the sector write ends with an ISP reset (#358)
    if rc == 0:
        _record_unit_edid(u, img, sector_addr, patched)
        log(f"EDID complete: unit {n}, {u['serial']}", "ALERT")
    return rc


@command("KVM: switch the input of test units over DDC/CI VCP 0x60 (scripts/kvm.py; unit flocks in serial order); read back with --verify",
         args="<D1|D2|D3|dp|hdmi1|hdmi2|next|here> --units 1,2 [--verify]", kind="action")
def cmd_kvm(extra: list[str]) -> int:
    return unit_ops.kvm(sys.modules[__name__], extra)


@command("mains power-cycle a unit via its relay (scripts/power_cycle.py)", args="[--unit N] [--on|--off]",
         kind="action")
def cmd_power_cycle(extra: list[str]) -> int:
    _layout_watch()
    n, u = _unit(extra)
    if not u["relay"]:
        log(f"unit {n} has no relay (scripts/devices.json)", "ERROR")
        return 1
    rc = _py("power_cycle.py", "--relay", u["relay"], *extra)
    if rc == 0 and "--off" not in extra:
        _host_time_now(n)                   # mains on: the fw clock restarted (#358)
    return rc


@command("which monitor input the cable is in, from the EDID port tag (scripts/edid_port.py, read-only; #28)",
         args="[--unit N]", kind="action")
def cmd_port(extra: list[str]) -> int:
    _n, u = _unit(extra)
    _done(extra, "port")
    sysfs = Path("/sys/class/drm") / u.get("_conn", u["connector"]) / "edid"
    return _py("edid_port.py", _bus(u), "--serial", u["serial"], "--sysfs", sysfs)


@command("active input port over ISP 0x4A (TMDS Rx2/Rx3 lock, scripts/isp_port.py); --draw leaves a panel up, MCU halted,"
         " until isp-port --clear (scaler reset)", args="[--unit N] [--draw | --clear]", kind="action")
def cmd_isp_port(extra: list[str]) -> int:
    _n, u = _unit(extra)
    draw, clear = _flag(extra, "--draw"), _flag(extra, "--clear")
    _done(extra, "isp-port")
    if clear:       # MCU halted by --draw: EDID may read silent, so the bus is the one whose 0x4A is in ISP mode
        b = next((x for x in i2cbus.list_buses(display_only=True) if _isp_halted(x)), None)
        if b is None:
            log("isp-port --clear: no bus with 0x4A in ISP mode (0x6F bit7); nothing to clear", "ERROR")
            return 1
        return _py("isp_port.py", b, "--serial", u["serial"], "--draw", "--reset",
                   "--identity", f"bus {b}: 0x4A reg 0x6F bit7 set (halted by isp-port --draw)")
    cur = _flashed(u)
    m, tag = cur.get("map"), cur.get("tag", "")
    return _py("isp_port.py", _bus(u), "--serial", u["serial"], *(["--map", m] if m else []),
               "--tag", tag.removeprefix(u["serial"] + "-"), *(["--draw"] if draw else []))


def _isp_halted(bus: int) -> bool:
    try:
        with i2cbus.Bus(bus) as b:
            return bool(b.read(0x4A, 0x6F, 1)[0] & 0x80)
    except OSError:
        return False


@command("reboot the scaler MCU over ISP (0xEE <- 0x02), <1 s, after the flash prepare (pending settings saved, #486); a dropped 0xEE ACK (AMD AUX errno 110) is checked by the ISP enable bit going off (#498); --synclog = save the new boot's sync log (units/<serial>-boot-*.log); use power-cycle if 0x4A is silent",
         args="[--unit N] [--synclog]", kind="action")
def cmd_reset(extra: list[str]) -> int:
    _layout_watch()
    synclog = _flag(extra, "--synclog")
    _n, u = _unit(extra)
    _done(extra, "reset")
    m = _flashed(u).get("map")      # #486: the 0xEE reset is unseen by the firmware: pending settings saved first (= flash prepare)
    if not m or _py("settings_keep.py", "prepare", "--bus", str(_bus(u)), "--serial", u["serial"], "--map", str(m)):
        log("reset: settings prepare not done (no map / failed, tmp/logs/settings_keep.log): a pending settings save may be lost", "WARN")
    rc = _py("rtd_reset.py", _bus(u), "--serial", u["serial"])
    if rc == 0:
        _host_time_now(_n)
        if synclog:       # #498: the second warm reset after a flash, its boot read
            _flash_synclog(u)
    return rc


def _dbg_py(bus: int, script: str, *args, keep_console: bool = False, **kw) -> int:
    """_py with debug slave 0x35 on the unit's DDC for the run (#79 runtime swap: DDC/CI owns it by default); swapped
    back afterwards only if this call swapped it (scripts/dbg_link.py). A console / pop-up the run opened is closed
    again unless keep_console (osd, gpio, menu: the pop-up is the point)."""
    import dbg_link
    with dbg_link.linked(int(bus), keep_console=keep_console):
        return _py(script, *args, **kw)


def _registry_verify(u: dict, bus: int) -> None:
    """The record's map must answer on the unit (scripts/fw_probe.py, reads only); stale -> exit with what is known."""
    if _dbg_py(bus, "fw_probe.py", bus, "--serial", u["serial"]):
        raise SystemExit(f"{u['serial']}: flash record does not match the running firmware (message above); nothing done")


@command("shared flash record (docs/flash-record.md): show = the unit's record, list = all units, "
         "scan = which known maps the running firmware answers (reads only), adopt IMAGE.bin = record it without flashing",
         args="[--unit N] show | list | scan [--max N] | adopt IMAGE.bin", kind="action")
def cmd_flash_record(extra: list[str]) -> int:
    mx = _opt(extra, "--max", None)
    _n, u = _unit(extra, lock=False)
    what, rest = (extra or ["show"])[0], (extra or ["show"])[1:]
    if what == "scan":
        _lock_unit(u)                       # the only form that reads the unit
        b = _live_bus(u)
        return _dbg_py(b, "fw_probe.py", b, "--serial", u["serial"], "--scan", *(["--max", mx] if isinstance(mx, str) else []))
    if what in ("show", "adopt", "list") and (what != "adopt" or len(rest) == 1):
        return _py("flash_registry.py", what, *([] if what == "list" else [u["serial"]]), *rest)
    raise SystemExit("flash-record: show | list | scan [--max N] | adopt IMAGE.bin; nothing done")


def _diag(u: dict, *args, bus: int | None = None) -> int:
    ids = _flashed(u).get("ids_tsv")
    more = ["--ids", ids] if ids else []
    b = bus if bus is not None else _live_bus(u)
    return _dbg_py(b, "rtd_diag.py", b, *(["--be"] if u["be"] else []), *args, *more)


@command("#79 debug link: on = debug slave 0x35 onto the unit's DDC (DDC/CI owns it by default; on --minutes N, "
         "255 = until off), off = back to DDC/CI, state = who answers", args="[--unit N] on|off|state [--minutes N]",
         kind="action")
def cmd_link(extra: list[str]) -> int:
    _n, u = _unit(extra)
    mins = _opt(extra, "--minutes")
    if mins is True or (extra[:1] not in (["on"], ["off"], ["state"])) or len(extra) != 1:
        raise SystemExit("link: on|off|state [--minutes N]; nothing done")
    return _py("dbg_link.py", extra[0], _bus(u), *(["--minutes", mins] if mins else []))


@command("read the diag block (boot stages, rates, self-test); --messages [--secs S] polls debug messages; "
         "--release un-halts a firmware left stopped by a killed --messages; --watch N re-reads",
         args="[--unit N] [--messages [--secs S] | --release | --watch N]", kind="action")
def cmd_diag(extra: list[str]) -> int:
    _n, u = _unit(extra)
    args = [f for f in ("--messages", "--release") if _flag(extra, f)]
    if len(args) > 1:
        raise SystemExit("diag: --messages and --release are exclusive; nothing done")
    for flag in ("--secs", "--watch"):
        v = _opt(extra, flag)
        if v is None:
            continue
        try:
            float(v)
        except (TypeError, ValueError):
            raise SystemExit(f"diag: {flag} needs a number; nothing done")
        if flag == "--secs" and "--messages" not in args:
            raise SystemExit("diag: --secs only applies to --messages; nothing done")
        args += [flag, v]
    _done(extra, "diag")
    return _diag(u, *args)


@command("log which I2C slaves answer through the first seconds after power-on", args="[--unit N] [--bus N] [--window S]",
         kind="action")
def cmd_probe(extra: list[str]) -> int:
    _n, u = _unit(extra)
    bus = _opt(extra, "--bus")              # EDID is silent while the unit boots, so _bus cannot find it then
    if bus is True:
        raise SystemExit("probe: --bus needs a value; nothing done")
    return _py("rtd_boot_probe.py", int(bus) if bus else _bus(u), *extra)


def _done(extra: list[str], what: str) -> None:
    """Refuse anything left in extra (typos, --help, stray options) before hardware is touched."""
    if extra:
        raise SystemExit(f"{what}: unknown/extra argument(s) {extra}; nothing done")


def _pairs(items: list[str], what: str) -> list[str]:
    """ADDR=VAL hex pairs, at least one; anything else is refused."""
    bad = [x for x in items if not re.fullmatch(r"[0-9a-fA-F]+=[0-9a-fA-F]+", x)]
    if bad or not items:
        raise SystemExit(f"{what}: need ADDR=VAL hex pairs (e.g. FE34=1), got {bad or 'none'}; nothing done")
    return items


def _fwmap(u: dict, given) -> str:
    """Link map of the image on the unit (the flashed tag); addresses from another image would poke the wrong bytes."""
    return str(flash_registry.map_for(u["serial"], given).resolve())


@command("OSD test events/keys/popup in the running firmware (debug slave 0x35, EDID-guarded)",
         args="[--unit N] [--cmd] [--map F] ACTION...", kind="action")
def cmd_osd(extra: list[str]) -> int:
    import osd_test
    _n, u = _unit(extra)
    cmdmode, given = _flag(extra, "--cmd"), _opt(extra, "--map")
    ok = set(osd_test.EVENTS) | set(osd_test.KEYS) | set(osd_test.CMD_ONLY)
    bad = [x for x in extra if x not in ok]
    if bad or not extra:
        raise SystemExit(f"osd: actions are {sorted(ok)}; got {bad or 'none'}; nothing done")
    cmdmode = cmdmode or any(x in osd_test.CMD_ONLY for x in extra)       # popup-only actions imply --cmd
    mp = _fwmap(u, given)
    b = _live_bus(u)
    return _dbg_py(b, "osd_test.py", b, "--serial", u["serial"], "--map", mp, *(["--cmd"] if cmdmode else []), *extra,
                   keep_console=True)


@command("clear the OSD diagnostics console (= osd clear, test cmd 0x27)", args="[--unit N] [--map F]", kind="action")
def cmd_diag_clear(extra: list[str]) -> int:
    return cmd_osd([*extra, "clear"])


@command("speaker ear test (#94): diagnostics console opened, firmware ear-test steps (VCP 0x63: speaker + amp, no amp, "
         "volume levels), each step's console line then its tones (each frequency announced on the console), volume checked after; "
         "times in tmp/logs/audio_test.log",
         args="[--unit N] [--only 1,2,..] [--freqs 200,1000,4000] [--secs S] [--map F]", kind="action")
def cmd_sound_test(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    more = []
    for flag, pat in (("--only", r"\d+(,\d+)*"), ("--freqs", r"\d+(,\d+)*"), ("--secs", r"\d+(\.\d+)?")):
        v = _opt(extra, flag)
        if v is None:
            continue
        if v is True or not re.fullmatch(pat, str(v)):
            raise SystemExit(f"sound-test: {flag} needs a value like {pat}; nothing done")
        more += [flag, v]
    _done(extra, "sound-test")
    b = _live_bus(u)        # DDC/CI (VCP 0x63) must answer; audio_test swaps the debug link in only to open the console
    return _py("audio_test.py", "steps", "--bus", b, "--serial", u["serial"], "--connector", u.get("_conn", u["connector"]),
               "--map", _fwmap(u, given), *more)


@command("settings registry (#67) on a unit: list | get NAME | set NAME VALUE | defaults | save | "
         "rows (the table, offline); --sim BIN runs the sim offline", args="[--unit N | --sim BIN] [--map F] [--no-confirm] CMD [ARGS]",
         kind="action")
def cmd_settings(extra: list[str]) -> int:
    return unit_ops.settings(sys.modules[__name__], extra)


@command("picture check of the firmware's OSD cards / selector / awto menu in fw_sim vs tests/golden/osd_cards (scripts/osd_golden.py, #263); --bless rewrites the goldens after a reviewed UI / model change",
         args="[--bless] [--only A,B] [IMAGE.bin]", kind="action")
def cmd_osd_golden(extra: list[str]) -> int:
    bless = _flag(extra, "--bless")
    only = _opt(extra, "--only")
    if only is True:
        raise SystemExit("osd-golden: --only needs shot names; nothing done")
    img = _image_arg(extra)
    if not img:
        imgs = sorted((p for p in FW.glob("*-be.bin") if not re.search(r"-(t0ev|clk\d+)-be\.bin$", p.name)), key=lambda p: p.stat().st_mtime)
        if not imgs:
            raise SystemExit("osd-golden: no image in tmp/fw (./dev.py build); nothing done")
        img = [str(imgs[-1])]
    b = Path(img[0])
    return _py("osd_golden.py", b, b.with_suffix(".map"), *(["--bless"] if bless else []), *(["--only", only] if only else []),
               env={"AWTO_SIM_CORE": "fast"})


@command("1 s alert tone on the unit's speaker (VCP 0xEB = 6): flash warning, or an agent calling Dan; --wait returns after the tone; every image, volume = the monitor VCP 0x62",
         args="[--unit N] [--wait]", kind="action")
def cmd_alert(extra: list[str]) -> int:
    _n, u = _unit(extra)
    return _py("alert.py", "--bus", str(_live_bus(u)), *(["--wait"] if _flag(extra, "--wait") else []))


@command("boot / sync log ring of a running unit, decoded (scripts/sync_log.py, #139); --whole = all episodes; --json = machine form; --dram = the DRAM log image's DDR history (all boots; --last K default 64, --boot B, --all, --since A --count K = a page; 77.7 entries/s over the debug link, unit 3 2026-11-27); --follow [--save] [--interval S] = poll and append to <main checkout>/tmp/logs/units/<serial>-sync.log (scripts/unit_log.py, tree-independent #358); --check-times LOG = a saved log's stated durations against its stamps (#494); --stages [LOG] = boot stages from the MCU reset, median / min / max over the boots (a saved LOG: no unit; flash / video-flash save one per install as units/<serial>-boot-*.log, #468)",
         args="[--unit N] [--map F] [--whole] [--json] [--stages [LOG]] [--dram [--last K | --boot B | --since ABS [--count K] [--since-gen G] | --all]] [--follow --save --interval S --once]", kind="action")
def cmd_synclog(extra: list[str]) -> int:
    if _flag(extra, "--follow"):                  # log-keep: poll the ring, append to tmp/logs/units/<serial>-sync.log (scripts/unit_log.py)
        _flag(extra, "--save")                    # saving is what follow does
        itv = _opt(extra, "--interval", None)
        n, _u = _unit(extra, lock=False)          # each poll is its own `dev.py synclog` and takes the unit flock for its read
        return _py("unit_log.py", "follow", "--unit", str(n), *(["--interval", str(itv)] if itv not in (None, True) else []),
                   *(["--once"] if _flag(extra, "--once") else []))
    return unit_ops.synclog(sys.modules[__name__], extra)


@command("n warm resets of a unit, one timeline row each (picture time, EDID read, scan call, stages), median at the end (scripts/sync_bench.py)",
         args="[--unit N] [--map F] [--runs 5] [--label NAME] [--switch AWAY,BACK]", kind="action")
def cmd_syncbench(extra: list[str]) -> int:
    given, runs, label, sw = _opt(extra, "--map"), _opt(extra, "--runs"), _opt(extra, "--label"), _opt(extra, "--switch")
    _n, u = _unit(extra)
    return _py("sync_bench.py", "--unit", str(_n), "--map", _fwmap(u, given), "--runs", runs or "5", "--label", label or "run", *(["--switch", sw] if sw else []))


@command("display on-time matrix: time-to-ACTIVE + stage splits per trigger (reset | ddc | key | switch | dpms), health after each (scripts/ontime_matrix.py)",
         args="--unit N | --units 1,2,3 --trigger reset|ddc|key|switch|dpms [--runs 3] [--label L]", kind="action")
def cmd_ontime(extra: list[str]) -> int:
    return _py("ontime_matrix.py", *extra)


@command("bench camera: frames from a unit restart to a good LCD picture; capture | runs | analyse | snap (one still of unit 3) (scripts/cam_frames.py; login in AWTO_CAM_USER / AWTO_CAM_PASS)",
         args="capture|runs --unit N [--action reset|sleepwake] [--n 5] [--main] | analyse CLIP [--sheet PNG]", kind="action")
def cmd_camframes(extra: list[str]) -> int:
    return _py("cam_frames.py", *extra)


@command("add a free-text line to the unit's diag log (host note, #273); "
         "--open-console opens the console first and leaves it open",
         args="[--unit N] [--map F] [--open-console] TEXT", kind="action")
def cmd_note(extra: list[str]) -> int:
    return unit_ops.note(sys.modules[__name__], extra)


@command("start / stop a full-screen screen or the alert tone by name (VCP 0xEB from fw/awto/savers.tsv: stop flash splash alert)",
         args="[--unit N] NAME", kind="action")
def cmd_saver(extra: list[str]) -> int:
    import saver_names
    _n, u = _unit(extra)
    rest = [x for i, x in enumerate(extra) if not x.startswith("-") and (i == 0 or extra[i - 1] != "--unit")]
    if len(rest) != 1 or rest[0] not in saver_names.names():
        raise SystemExit(f"saver: one of {saver_names.names()}; got {rest}; nothing done")
    return _py("saver_ctl.py", _live_bus(u), rest[0])


@command("our OSD menu over I2C (#67): keyboard uses the computer arrows; state | key K | hold KEYS MS | open PAGE | "
         "select ITEM | set ITEM V | get ITEM | back | close | walk (every page + item checked against the registry; "
         "--png DIR renders pages in the sim)",
         args="[--unit N | --sim BIN] [--map F] [--png DIR] CMD [ARGS]", kind="action")
def cmd_menu(extra: list[str]) -> int:
    sim, given, png = _opt(extra, "--sim"), _opt(extra, "--map"), _opt(extra, "--png")
    pa = ["--png", png] if png else []
    if sim:
        return _py("menu_cli.py", "--sim", sim, "--map", given or str(Path(sim).with_suffix(".map")), *pa, *extra)
    _n, u = _unit(extra)
    b = _live_bus(u)
    return _dbg_py(b, "menu_cli.py", "--bus", str(b), "--serial", u["serial"], "--map", _fwmap(u, given), *pa, *extra,
                   keep_console=True)


@command("eyes-free health of a running unit (debug slave 0x35, 100 kHz): diag stage, loop rate, mode/power state, "
         "input timing vs host, backlight/panel pins, OSD round-trips; PASS/FAIL + exit code",
         args="[--unit N] [--map F] [--host-mode WxH@HZ] [--no-osd] | --sim BIN", kind="action")
def cmd_health(extra: list[str]) -> int:
    sim = _opt(extra, "--sim")
    if sim:                                                  # firmware simulator, no hardware (#38); map = BIN with .map
        if sim is True or not Path(str(sim)).is_file() or not Path(str(sim)).with_suffix(".map").is_file():
            raise SystemExit("health --sim BIN: needs an image path with BIN's .map beside it; nothing done")
        _done(extra, "health --sim")
        return _py("unit_health.py", "--sim", Path(str(sim)).resolve(), Path(str(sim)).resolve().with_suffix(".map"))
    _n, u = _unit(extra)
    given, hm = _opt(extra, "--map"), _opt(extra, "--host-mode")
    if given is True or hm is True:
        raise SystemExit("health: --map/--host-mode need a value; nothing done")
    no_osd = _flag(extra, "--no-osd")
    _done(extra, "health")
    mp = _fwmap(u, given)
    b = _live_bus(u)
    if not given:
        _registry_verify(u, b)
    rc = _dbg_py(b, "unit_health.py", b, "--serial", u["serial"], "--map", mp,
                 *(["--host-mode", hm] if hm else ["--gdctl", u["gdctl"]]), *(["--no-osd"] if no_osd else []))
    if rc and (why := _host_off(u)):
        log(f"health rc={rc}{why}", "WARN")
    return rc


@command("write scaler registers over ISP (MCU halted), read back; --reset reboots", args="[--unit N] [--reset] ADDR=VAL...",
         kind="action")
def cmd_poke(extra: list[str]) -> int:
    _n, u = _unit(extra)
    reset = _flag(extra, "--reset")
    pokes = _pairs(extra, "poke")
    return _py("rtd_reg_poke.py", _bus(u), "--serial", u["serial"], *pokes, *(["--reset"] if reset else []))


@command("read scaler register pages / ports over ISP into tmp/regs/ (halts the MCU, resets after)",
         args="[--unit N] [--pages 00,01|all] [--port A:D:N] [--ports all] [--resume F]", kind="action")
def cmd_dump(extra: list[str]) -> int:
    _n, u = _unit(extra)
    opts = []
    for flag in ("--pages", "--ports", "--resume"):
        v = _opt(extra, flag)
        if v is not None:
            if v is True:
                raise SystemExit(f"dump: {flag} needs a value; nothing done")
            opts += [flag, v]
    while "--port" in extra:
        v = _opt(extra, "--port")
        if v is True:
            raise SystemExit("dump: --port needs a value; nothing done")
        opts += ["--port", v]
    _done(extra, "dump")
    return _py("rtd_reg_dump.py", _bus(u), "--serial", u["serial"], *opts)


@command("write XDATA bytes in the running firmware over debug slave 0x35", args="[--unit N] [--map F] [--label L] ADDR=VAL...",
         kind="action")
def cmd_dbg_write(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given, label = _opt(extra, "--map"), _opt(extra, "--label", "")
    if label is True:
        raise SystemExit("dbg-write: --label needs a value; nothing done")
    writes = _pairs(extra, "dbg-write")
    b = _live_bus(u)
    return _dbg_py(b, "rtd_dbg_write.py", b, "--serial", u["serial"], "--map", _fwmap(u, given), "--label", label, *writes)


@command("read live XDATA via debug slave 0x35 (addr|symbol[:len])", args="[--unit N] [--map F] [--halt] ITEM...",
         kind="action")
def cmd_dbg_read(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given, halt = _opt(extra, "--map"), _flag(extra, "--halt")
    bad = [x for x in extra if x.startswith("-")]
    if bad or not extra:
        raise SystemExit(f"dbg-read: need ITEMs (addr|symbol[:len]); bad {bad or 'none'}; nothing done")
    b = _live_bus(u)
    return _dbg_py(b, "rtd_dbg_read.py", b, "--map", _fwmap(u, given), *(["--halt"] if halt else []), *extra)


@command("input selector check with injected keys (scripts/selector_check.py): opens on the current input, no support keeps it "
         "open (#141 q3), SOURCE order Auto, HDMI-1, HDMI-2, DP-1 (#137 q1), MENU cancels", args="[--unit N] [--map F]", kind="action")
def cmd_selector_check(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    b = _live_bus(u)
    return _dbg_py(b, "selector_check.py", _fwmap(u, given), "--bus", b, "--serial", u["serial"])


@command("OSD SRAM hardware tests (image built with -D _AWTO_OSD_HWTEST; docs/osd-hw-tests.md): regs t1 t2 t3 ladder cycle cyclestop t6 ot8 ot8off ot8full stop",
         args="[--unit N] [--map F] [--frames N] [--free-s S] [--cal] TEST...", kind="action")
def cmd_osd_hw_test(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    opts = []
    for flag in ("--frames", "--free-s"):
        v = _opt(extra, flag)
        if v is True:
            raise SystemExit(f"osd-hw-test: {flag} needs a value; nothing done")
        if v is not None:
            opts += [flag, v]
    if _flag(extra, "--cal"):
        opts.append("--cal")
    bad = [x for x in extra if x.startswith("-")]
    if bad or not extra:
        raise SystemExit(f"osd-hw-test: need TESTs; bad {bad or 'none'}; nothing done")
    m = Path(_fwmap(u, given))
    return _py("osd_hw_test.py", "--bus", _live_bus(u), "--serial", u["serial"], "--map", m, "--bin", m.with_suffix(".bin"), *opts, *extra)


@command("MCU / flash clock sweep at run time (image built with -D _AWTO_OSD_HWTEST; docs/clock-sweep.md): STEP names or all-mcu / all-flash / all-175, --sim runs it in the firmware sim",
         args="[--unit N] [--map F] [--sim] [--continue-on-fail] [--max-m2pll-mhz N] [--keep NAMES] [--override NAME=VAL] [--retry] [--stop-after N] [--allow-overclock-flash] [--tune-first] [--no-fps] [--rb-probe] STEP...", kind="action")
def cmd_clk_sweep(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    sim, cont = _flag(extra, "--sim"), _flag(extra, "--continue-on-fail")
    more = [f for f in ("--allow-overclock-flash", "--tune-first", "--no-fps", "--rb-probe") if _flag(extra, f)]
    pll_opts = []
    for flag in ("--max-m2pll-mhz", "--keep", "--override", "--stop-after"):
        v = _opt(extra, flag)
        if v is True:
            raise SystemExit(f"clk-sweep: {flag} needs a value; nothing done")
        if v is not None:
            pll_opts += [flag, v]
    if _flag(extra, "--retry"):
        pll_opts.append("--retry")
    bad = [x for x in extra if x.startswith("-")]
    if bad or not extra:
        raise SystemExit(f"clk-sweep: need STEPs; bad {bad or 'none'}; nothing done")
    m = Path(_fwmap(u, given))
    opts = (["--sim"] if sim else ["--bus", _live_bus(u), "--serial", u["serial"]]) + (["--continue-on-fail"] if cont else []) + pll_opts + more
    return _py("clk_sweep.py", *opts, "--map", m, "--bin", m.with_suffix(".bin"), *extra)


@command("OSD write-rate sweep (image built with -D _AWTO_OSD_HWTEST; docs/osd-write-sweep.md): groups base fff1 fffb ffbc burst state size combo hold autorevert, --sim runs it in the firmware sim",
         args="[--unit N] [--map F] [--sim] [--continue-on-fail] GROUP...", kind="action")
def cmd_osd_sweep(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    sim, cont = _flag(extra, "--sim"), _flag(extra, "--continue-on-fail")
    bad = [x for x in extra if x.startswith("-")]
    if bad or not extra:
        raise SystemExit(f"osd-sweep: need GROUPs; bad {bad or 'none'}; nothing done")
    m = Path(_fwmap(u, given))
    opts = (["--sim"] if sim else ["--bus", _live_bus(u), "--serial", u["serial"]]) + (["--continue-on-fail"] if cont else [])
    return _py("osd_sweep.py", *opts, "--map", m, "--bin", m.with_suffix(".bin"), *extra)


@command("OSD data port byte-loss experiments (image built with -D _AWTO_OSD_HWTEST; docs/osd-port-loss.md): groups base gap gapcont pos hidden fff1 fffb ea sync, --sim runs them in the firmware sim",
         args="[--unit N] [--map F] [--sim] GROUP...", kind="action")
def cmd_osd_port_loss(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    sim = _flag(extra, "--sim")
    bad = [x for x in extra if x.startswith("-")]
    if bad or not extra:
        raise SystemExit(f"osd-port-loss: need GROUPs; bad {bad or 'none'}; nothing done")
    m = Path(_fwmap(u, given))
    opts = ["--sim"] if sim else ["--bus", _live_bus(u), "--serial", u["serial"]]
    return _py("osd_port_loss.py", *opts, "--map", m, "--bin", m.with_suffix(".bin"), *extra)


@command("clock step soak (image built with -D _AWTO_OSD_HWTEST; docs/clock-sweep.md): STEP MINUTES; checks, IOSC trim, resets every 30 s",
         args="[--unit N] [--map F] [--nvram 0|7] STEP MINUTES", kind="action")
def cmd_clk_soak(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    nv = _opt(extra, "--nvram")
    extra = (["--nvram", nv] if nv else []) + extra
    if len(extra) != (4 if nv else 2) or any(x.startswith("-") for x in extra if x != "--nvram"):
        raise SystemExit("clk-soak: STEP MINUTES; nothing done")
    m = Path(_fwmap(u, given))
    return _py("clk_soak.py", "--bus", _live_bus(u), "--serial", u["serial"], "--map", m, "--bin", m.with_suffix(".bin"), *extra)


@command("DDR PHY speed sensor (DSS) read next to the IOSC trim counter; writes ONE channel's CTRL_3 and restores it (Dan 2026-11-18; image built with -D _AWTO_OSD_HWTEST for --step)",
         args="[--unit N] [--map F] [--chan A|B] [--step STEP] [--reps N]", kind="action")
def cmd_dss_probe(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given = _opt(extra, "--map")
    m = Path(_fwmap(u, given))
    return _py("dss_probe.py", "--bus", _live_bus(u), "--serial", u["serial"], "--map", m, "--bin", m.with_suffix(".bin"), *extra)


@command("DDR draw ops in the monitor (freeze image, -D _AWTO_FREEZE=_ON; docs/ddr-draw.md): fill hline vline grid circle figure bars frame gradh gradv masktest, each timed (fw ms, MB/s)",
         args="[--unit N] [--map F] [--no-prep] [--hold S] [--count] OP:key=val,... [OP:...]", kind="action")
def cmd_ddr_draw(extra: list[str]) -> int:
    n, u = _unit(extra)
    given = _opt(extra, "--map")
    m = Path(_fwmap(u, given))
    return _py("ddr_draw.py", "--unit", n, "--bus", _live_bus(u), "--map", m, *extra)


@command("DDR address-in-data fill + read-back of the shown block (freeze image; docs/ddr-draw.md): single reads, normal + inverted pass, mismatches by address bit; --double --extend --watch",
         args="[--unit N] [--map F] [--seed S] [--double] [--extend] [--watch] [--hold S]", kind="action")
def cmd_ddr_addr(extra: list[str]) -> int:
    n, u = _unit(extra)
    given = _opt(extra, "--map")
    m = Path(_fwmap(u, given))
    return _py("ddr_addr_test.py", "--unit", n, "--bus", _live_bus(u), "--map", m, *extra)


@command("DDR address-in-data marker on chip A / B (port a|b|ab, default units 0x200000.., 2.5 MB): fill | verify (freeze image; survival over an event, scripts/ddr_keep_probe.py)",
         args="[--unit N] [--map F] [--port a|b|ab] [--blk0 B] [--blocks N] [--no-prep] [--label TEXT] fill|verify|cmd 0xNN", kind="action")
def cmd_ddr_keep(extra: list[str]) -> int:
    n, u = _unit(extra)
    given = _opt(extra, "--map")
    b = _live_bus(u)
    return _dbg_py(b, "ddr_keep_probe.py", "--unit", n, "--bus", b, "--map", Path(_fwmap(u, given)), *extra)


@command("does a video frame land byte-exact in DDR? test frame on the unit, freeze, sampled DDR read-back, exact compare (scripts/ddr_capture_check.py; a few seconds on screen)",
         args="[--unit N] run | run-levels | run-rows [--size WxH] [--seed S] [--cap-s S] | probe [--size WxH] | analyse [READS.json]", kind="action")
def cmd_ddr_capture(extra: list[str]) -> int:
    n, u = _unit(extra)
    if extra[:1] == ["analyse"]:
        return _py("ddr_capture_check.py", *extra)
    b = _live_bus(u)
    return _dbg_py(b, "ddr_capture_check.py", "--unit", n, "--bus", b, "--connector", u["gdctl"], *extra)


@command("flash over video, stage 2 (#403, docs/video-flash-design.md): send = encoded sector-list frame on the unit (few seconds), freeze, sampled DDR read-back, host decode; fw = the unit's own firmware pre-validate (stage 3, test cmd 0x12); write = stage 4, the unit writes its scratch sector from the frame (test cmd 0x13); --isp-verify (write / image) = an extra ISP read-back after the firmware's CRC32 verify; isp-read = one sector over ISP; check = decode a saved read set (no hardware, no flash write)",
         args="[--unit N] send [--image BIN] [--sectors 45,108,138] [--cap-s S] | fw [--sectors 1,2,3|all] | write [--sector 0xF8000] [--engine [--copy b]] [--verify] [--isp-verify] | image [--image NEW.bin --changed-from RUNNING.bin] [--copy a|b | --run k | --part k/n] [--verify] [--isp-verify] | isp-read [--sector A] [--expect blank|pattern] | check [READS.json]", kind="action")
def cmd_video_flash(extra: list[str]) -> int:
    n, u = _unit(extra)
    isp_verify = _flag(extra, "--isp-verify")     # off by default: the firmware's per-sector read-back CRC32 is the verify (Dan 2026-12-02)
    if extra[:1] == ["check"]:
        return _py("video_flash_check.py", *extra)
    extra = _resolve_changed_from(u, extra)       # #483: before the host display / unit is touched
    if extra[:1] in (["send"], ["fw"], ["write"], ["image"]) and (why := host_pixel_format.frame_refusal(_conn(u))):
        raise SystemExit(f"video-flash refused, nothing sent: {why}")
    if extra[:1] in (["write"], ["isp-read"], ["image"]):
        _py("host_dpms.py", "on")                 # #397: a blanked host shows no frame (and NVIDIA may drop the link)
    if extra[:1] == ["isp-read"]:
        return _py("video_flash_check.py", "--unit", n, "--bus", _live_bus(u), *extra)
    import host_dpms
    with host_dpms.awake(f"video-flash {extra[0] if extra else ''} unit {n}"):   # #397: screensaver off, idle inhibit for the run
        return _video_flash_run(n, u, extra, isp_verify)


def _resolve_changed_from(u: dict, extra: list[str]) -> list[str]:
    """#483: --changed-from FILE must exist; no value = the unit's flash record bin (the running image), printed. Returns extra with the file in place."""
    if "--changed-from" not in extra:
        return extra
    i = extra.index("--changed-from")
    rec_bin = _flashed(u).get("image") or ""
    if i + 1 >= len(extra) or extra[i + 1].startswith("--"):
        if not rec_bin:
            raise SystemExit(f"video-flash: --changed-from has no value and {u['serial']} has no flash record bin; name the running image's .bin")
        log(f"video-flash: --changed-from not given a file: using the flash record's image {rec_bin}")
        return [*extra[:i + 1], str(rec_bin), *extra[i + 1:]]
    old = Path(extra[i + 1])
    if not old.is_file():
        raise SystemExit(f"video-flash: --changed-from {old} not found; nothing sent. The running image of {u['serial']} (flash record): "
                         f"{rec_bin or 'none recorded'}; pass it, or no value to use it")
    return extra


def _video_flash_run(n: str, u: dict, extra: list[str], isp_verify: bool) -> int:
    b = _live_bus(u)
    if extra[:1] == ["write"]:
        fwmap = str(_fwmap(u, _opt(extra, "--map")))
        sec = _opt(extra, "--sector")
        sec = ["--sector", sec] if isinstance(sec, str) else []
        eng = ["--engine"] if _opt(extra, "--engine") else []
        cp = _opt(extra, "--copy")
        eng += ["--copy", cp] if isinstance(cp, str) else []                                    # --engine --copy b: scratch run on copy B (0x18)
        eng += ["--verify"] if "--verify" in extra else []                                       # full pre-pass before the erase (default off)
        rc = _dbg_py(b, "video_flash_check.py", "--unit", n, "--bus", b, "--connector", u["gdctl"], "--map", fwmap, "write", *sec, *eng)
        if rc or not isp_verify:
            return rc
        return _py("video_flash_check.py", "--unit", n, "--bus", _live_bus(u), "isp-read", "--expect", "pattern", *sec)   # outside the debug link
    img = [] if "--image" in extra else ["--image", _flashed(u)["image"]]
    fwmap = ["--map", str(_fwmap(u, _opt(extra, "--map")))] if extra[:1] in (["fw"], ["image"], ["send"], ["probe"]) else []   # send / probe: g_stAwtoFrz (#418)
    whole = extra[:1] == ["image"] and not {"--part", "--run", "--copy"} & set(extra)
    if whole and "--changed-from" in extra:
        new = Path(extra[extra.index("--image") + 1]) if "--image" in extra else Path(img[1])
        old = Path(extra[extra.index("--changed-from") + 1])
        from video_flash_check import IMG_END
        if new.read_bytes()[:IMG_END] == old.read_bytes()[:IMG_END]:
            log(f"video-flash: {new.name} = {old.name} in banks 0-14: nothing to send, nothing recorded (#434)")
            return 0
        _flash_prepare(u, int(b), fwmap[1])       # #404 / #434: pending settings saved before the run's self-reset
        rc = _video_install_runs(n, u, b, img, fwmap, extra, new, old)
        if rc == 0:
            rc = _video_install_done(u, n, new)
        return rc
    if extra[:1] == ["image"]:
        _flash_prepare(u, int(b), fwmap[1])       # every image run ends in a self-reset (#434)
    rc = _dbg_py(b, "video_flash_check.py", "--unit", n, "--bus", b, "--connector", u["gdctl"], *img, *fwmap, *extra,
                 keep_console=extra[:1] == ["image"])   # #472: an image run ends in a self-reset; its boot's console (post-flash hold) stays
    if rc and (why := _host_off(u)):
        log(f"video-flash rc={rc}{why}", "WARN")
    if rc == 0 and whole:                         # #434: any verified whole-image run goes in the flash record
        rc = _video_install_done(u, n, Path(img[1] if img else extra[extra.index("--image") + 1]))
    elif rc == 0 and extra[:1] == ["image"] and "--run" in extra and "--changed-from" in extra:
        res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
        if res.get("run") and res.get("run") == res.get("runs"):    # #437: the last run of a resumed install records it
            rc = _video_install_done(u, n, Path(img[1] if img else extra[extra.index("--image") + 1]))
    if rc == 0 and isp_verify and extra[:1] == ["image"]:  # the last sector the engine wrote (bank 0 common, boot_last)
        res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
        new = img[1] if img else extra[extra.index("--image") + 1]
        return _py("video_flash_check.py", "--unit", n, "--bus", _live_bus(u), "isp-read", "--sector", hex(res["last"] * 4096),
                   "--expect", "image", "--image", new)
    return rc


def _video_install_runs(n: str, u: dict, b: str, img: list, fwmap: list, extra: list[str], new: Path, old: Path) -> int:
    """Dual writer (#403): run 1 = the copy whose bank is untouched (both touched: A over all but bank 14), self-reset into NEW; run 2 = B over
    bank 14 (video_flash_check.install_runs). Run 2 polls with NEW's map; both read the result from NEW's boot. Each run waits for
    ACTIVE before its arm (#437). A failed run 2 leaves NEW + old bank 14: the flash record is marked mixed with the resume command."""
    newmap = new.with_suffix(".map")
    if not newmap.exists():
        raise SystemExit(f"video-flash: {newmap} missing (the map of {new.name}): needed for the result after the self-reset; nothing sent")
    rest = [x for i, x in enumerate(extra) if x != "--map" and (i == 0 or extra[i - 1] != "--map")]
    for k in (1, 2):
        mp = fwmap if k == 1 else ["--map", str(newmap)]
        for attempt in (1, 2):
            rc = _dbg_py(b, "video_flash_check.py", "--unit", n, "--bus", b, "--connector", u["gdctl"], *img, *mp, "--map-after", str(newmap),
                         *rest, "--run", str(k), keep_console=True)    # #472: the run's self-reset boot keeps its post-flash console
            if rc and k > 1 and attempt == 1 and _video_run_retry(n, u, b, new, newmap, k):
                continue
            break
        if rc:
            if why := _host_off(u):
                log(f"video-flash run {k} rc={rc}{why}", "WARN")
            if _video_rescue(n, u, new, k):
                return rc
            if k > 1:
                _video_mixed(n, u, new, old, newmap, k)
            return rc
        res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
        if int(res.get("runs") or 0) <= k:     # no-change: 0 (an older writer wrote [], #434)
            return 0
        log(f"video-flash: run {k} of {res['runs']} done (copy {res.get('copy', '?').upper()}), unit on {new.name} except bank 14; run {k + 1} next")
    return 0


def _video_run_retry(n: str, u: dict, b: str, new: Path, newmap: Path, k: int) -> bool:
    """#491 / #496: run k (copy B) failed after run k-1 reset the unit into NEW. The same run rewrites the same sectors from the frame, so it
    is repeated ONCE when the failed run left the unit alive and without an erase it did not finish (not isp_rescue). The failed boot's sync
    log is saved first (units/<serial>-vfretry-*.log): the cause of the lost run. True = run again."""
    try:
        res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
    except (OSError, ValueError):
        return False
    if res.get("isp_rescue") or res.get("not_active"):
        return False
    import unit_log
    out = unit_log.LOGDIR / f"{u['serial']}-vfretry-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{new.stem}.log"
    try:
        _dbg_py(b, "sync_log.py", b, "--serial", u["serial"], "--map", str(newmap), "--save", out, keep_console=True)
    except (SystemExit, OSError, i2cbus.NoHardware) as e:
        log(f"video-flash: run {k} failed; its boot sync log not read ({e})", "WARN")
        return False
    if not out.exists():
        log(f"video-flash: run {k} failed and the unit's sync log could not be read (tmp/logs/sync_log.log): not repeating the run", "WARN")
        return False
    log(f"video-flash: run {k} failed (writer did not finish; unit answers, state: {res.get('unit_state')}); sync log of the failed boot {out}; "
        f"repeating run {k} once (same sectors, same checks, ACTIVE wait first)", "WARN")
    return True


def _video_rescue(n: str, u: dict, new: Path, k: int) -> bool:
    """#485: run k stopped after an erase with the copy halted or deaf (video_flash_check unit_state): only ISP recovers the unit."""
    try:
        res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
    except (OSError, ValueError):
        return False
    if not res.get("isp_rescue"):
        return False
    flash_registry.invalidate(u["serial"], new, f"video install run {k} failed after an erase: {res.get('unit_state')}")
    log(f"video-flash: run {k} failed: {u['serial']} {res.get('unit_state')}. ISP rescue needed: ./dev.py flash --reason rescue --unit {n} --full", "FATAL")
    return True


def _video_mixed(n: str, u: dict, new: Path, old: Path, newmap: Path, k: int) -> None:
    """#437: run k failed after run k-1 reset the unit into NEW: banks 0-13 NEW, bank 14 old (the unit's boot line 'writer copies:2'
    says the same). Flash record = mid-flash (no tag) + the command that finishes the install and records it."""
    cmd = f"./dev.py video-flash --unit {n} image --image {new} --changed-from {old} --map {newmap} --run {k}"
    flash_registry.invalidate(u["serial"], new, f"video install run {k} failed: banks 0-13 {new.name}, bank 14 {old.name}")
    flash_registry.update(u["serial"], mixed=f"bank 14 = {old.name}", resume=cmd)
    log(f"video-flash: run {k} failed: {u['serial']} holds a MIXED image ({new.name} except bank 14 = {old.name}); it runs. "
        f"Finish the install (records it): {cmd}", "FATAL")


def _video_install_done(u: dict, n: str, new: Path) -> int:
    """After `video-flash image --changed-from` (#403): the shared flash record + archive, as a flash does. The device manifest: written by
    the writer copy as the frame's last sector (images with AwtoVfArm; the per-sector read-back CRC32 is the proof), else the legacy ISP
    session that CRC-proves the device holds NEW and writes it (rtd_flash_image --manifest-only; its exit reset boots NEW)."""
    res = json.loads((REPO / "tmp/logs/video_flash_image.json").read_text())
    if res.get("nochange"):
        log(f"video-flash: no sector of {new.name} changed: nothing written, no manifest step, record unchanged (#434)")
        return 0
    if res.get("manifest"):
        import flash_state
        img = new.read_bytes()
        path = flash_state.manifest_path(u["serial"])                       # rtd_flash_image's default; MIXED tracking, deploy, unit state
        st = flash_state.FlashState.load(path, u["serial"], log) or flash_state.FlashState.empty(path, u["serial"])
        st.sectors[:len(img) // flash_state.SECTOR] = flash_state.sector_hashes(img)
        st.save(image=new.name.removesuffix(".bin"), image_size=len(img), source="write", commit=flash_state.git_commit(REPO))
        log(f"video-flash: device manifest for {new.name} written by the unit (last sector of the frame, read-back CRC32); no ISP session")
        return _video_record(u, n, new)
    return _video_manifest_isp(u, n, new)


def _video_manifest_isp(u: dict, n: str, new: Path) -> int:
    bus = int(_bus(u))
    kind = i2cbus.bus_kind(bus, u.get("bus_kind"))
    with i2cbus.fast_bus(bus) as khz:
        log(f"video-flash: device manifest for {new.name} over ISP, bus {bus} at {khz} kHz")
        rc = _py("rtd_flash_image.py", bus, new, "--serial", u["serial"], "--write", "--no-backup", "--manifest-only",
                 *(["--bus-kind", kind] if kind != "unknown" else []),
                 *(["--read-chunk", "256"] if not i2cbus.adapter_name(bus).startswith("i915") else []),
                 "--tag", new.name.removesuffix(".bin"), shield=True)
    if rc:
        log(f"video-flash: manifest step rc {rc} (tmp/logs/rtd_flash_image.log): flash record NOT updated; the next I2C flash diffs from the device", "WARN")
        return rc
    return _video_record(u, n, new)


def _video_record(u: dict, n: str, new: Path) -> int:
    rec = flash_registry.record(u["serial"], new)
    log(f"video-flash: recorded {rec['tag']} ({rec['sha256'][:12]}) in the shared flash record")
    if _py("fw_archive.py", new):
        log(f"video-flash: fw_archive.py failed for {new} (see tmp/logs/fw_archive.log)")
    _host_time_now(n)
    _flash_synclog(u)
    return 0


@command("capture / flash-frame state over the debug link, read-only (scripts/cap_state.py, #415 / #419): P5_AC, CAP_M1/M2 freeze + status, MCU_DC mux, memory force, freeze record, video-flash result; run it BEFORE any reset when a flash frame never lands; --flash-mode: capture addresses + DRAM log samples in and out of flash-frame mode (#431); --pattern: host pattern, DDR lines + DCR in both modes = is the input black? (#419)",
         args="[--unit N] [--map F] [--scan N] [--flash-mode | --pattern]", kind="action")
def cmd_cap_state(extra: list[str]) -> int:
    n, u = _unit(extra)
    given, scan = _opt(extra, "--map"), _opt(extra, "--scan")
    b = _live_bus(u)
    return _dbg_py(b, "cap_state.py", "--unit", n, "--bus", b, "--map", Path(_fwmap(u, given)), *(["--scan", scan] if isinstance(scan, str) else []),
                   *(["--flash-mode"] if _flag(extra, "--flash-mode") else []), *(["--pattern", u["gdctl"]] if _flag(extra, "--pattern") else []))


@command("host-note lines from the DDR note store over the debug link (docs/note-store.md): --last K | --seq S ...",
         args="[--unit N] [--map F] [--last K | --seq S ...]", kind="action")
def cmd_ddr_notes(extra: list[str]) -> int:
    n, u = _unit(extra)
    given = _opt(extra, "--map")
    b = _live_bus(u)
    return _dbg_py(b, "ddr_note_read.py", "--unit", n, "--bus", b, "--map", Path(_fwmap(u, given)), *extra)


@command("read-only I2C address probe of the unit's host bus (i2cdetect -r, then i2cget regs 0..F of every extra ACKing address; no writes)",
         args="[--unit N] [--reps N] [--halt] [--extras]", kind="action")
def cmd_i2c_probe(extra: list[str]) -> int:
    _n, u = _unit(extra)
    if _flag(extra, "--extras"):                                  # multi-byte 0x4A / 0x4B reads + SCDC offsets (i2c_probe2.py)
        return _py("i2c_probe2.py", "--bus", _live_bus(u), "--serial", u["serial"], *extra)
    return _py("i2c_probe.py", "--bus", _live_bus(u), "--serial", u["serial"], *extra)


@command("unused GPIO inputs: snapshot | watch changes | open/close the live OSD screen over I2C",
         args="[--unit N] [--map F] [--secs S] snapshot|watch|open|close", kind="action")
def cmd_gpio(extra: list[str]) -> int:
    _n, u = _unit(extra)
    given, secs = _opt(extra, "--map"), _opt(extra, "--secs")
    if len(extra) != 1 or extra[0] not in ("snapshot", "watch", "open", "close"):
        raise SystemExit("gpio: snapshot|watch|open|close [--secs S]; nothing done")
    if secs is True:
        raise SystemExit("gpio: --secs needs a number; nothing done")
    b = _live_bus(u)
    return _dbg_py(b, "gpio_diag.py", b, extra[0], "--serial", u["serial"], "--map", _fwmap(u, given),
                   *(["--secs", secs] if secs else []), keep_console=True)


@command("read the sink's HDMI SCDC registers (0x54), read-only", args="[--unit N]", kind="action")
def cmd_scdc(extra: list[str]) -> int:
    _n, u = _unit(extra)
    _done(extra, "scdc")
    return _py("hdmi_scdc.py", _bus(u))


@command("DDC/CI on the unit's own bus (Set VCP direct, the rest via ddcutil): list | get CODE | set CODE VALUE | sleep | wake | brightness N",
         args="[--unit N] list|get CODE [CODE...]|set CODE VALUE|sleep|wake|brightness N", kind="action")
def cmd_ddc(extra: list[str]) -> int:
    return unit_ops.ddc(sys.modules[__name__], extra)


@command("raw I2C transfer on the unit's EDID-proven bus: ADDR [BYTES...] [--read N]",
         args="[--unit N] [--dp] ADDR [BYTES...] [--read N]", kind="action")
def cmd_i2c(extra: list[str]) -> int:
    return unit_ops.i2c(sys.modules[__name__], extra)


@command("drive the running monitor GUI window through its control port (#276; never started by this): list | state | select | get | set | save | kvm | "
         "saver | run | health | synclog | note | host-time | vcp | i2c | ddc | drag | flash-status | events | quit, or flag form: --serial S --kvm hdmi-1 --save",
         args="[--serial S | --unit N] [--hdmi|--dp] [--confirm] [--json] CMD ... | --kvm T --set NAME=VALUE --volume N --mute on --save --i2c ADDR BYTES",
         kind="action")
def cmd_gui(extra: list[str]) -> int:
    import gui_client
    try:
        return gui_client.run_gui(extra, _default_unit(), say=_say)
    except gui_client.GuiError as e:
        _say(f"gui: {e}")
        return 2


@command("identify the unit: EDID, DDC caps, scaler chip, flash params (ISP session halts the MCU, reboots after)",
         args="[--unit N] [--no-isp] [--json]", kind="action")
def cmd_identify(extra: list[str]) -> int:
    _n, u = _unit(extra)
    flags = [f for f in ("--no-isp", "--json") if _flag(extra, f)]
    _done(extra, "identify")
    return _py("rtd_identify.py", _bus(u), *flags)


@command("read-throughput benchmark of the unit's bus (EDID 0x50 + ISP 0x4A reads)", args="[--unit N]", kind="action")
def cmd_bench(extra: list[str]) -> int:
    _n, u = _unit(extra)
    _done(extra, "bench")
    return _py("i2c_bench.py", _bus(u))


RECOVER_BUS_WAIT_S = 5.0   # EDID returns ~1-2 s after the relay closes; 5 s = 2.5x; expiry: SystemExit, unit left powered


@command("recover a wedged unit: mains cycle, hold it in the safe window, reflash (default: last flashed)",
         args="[--unit N] [--bus N] [--write-mode byte|burst] [--any-image] [--force-ungated] [image.bin]", kind="action")
def cmd_recover(extra: list[str]) -> int:
    _layout_watch()
    n, u = _unit(extra)
    wmode = _opt(extra, "--write-mode")     # None: devices.json write_mode (cmd_flash)
    wm = ["--write-mode", wmode] if isinstance(wmode, str) else []
    any_image = _flag(extra, "--any-image")
    ungated = _flag(extra, "--force-ungated")
    given_bus = _opt(extra, "--bus")        # caller-proven bus (EDID silent); still needs this unit's relay cycle
    img = _image_arg(extra) or [_flashed(u).get("image", "")]
    # everything that can refuse does so BEFORE the relay: image exists, is a .bin, belongs to this unit (#52.3)
    p = Path(img[0]) if img[0] else None
    if p is None or p.suffix != ".bin" or not p.is_file():
        raise SystemExit(f"recover: no usable image ({img[0] or 'no image in the flash record'!r}); give one; nothing done")
    if not any_image:
        check_image_identity(u, p)
    check_gated(p, ungated)                 # refuse before the relay too
    disk_guard.require_free("recover")      # and before the ISP reset / relay cycle (#96)
    try:
        bus = _bus(u)                       # unit still answering: identity proven by EDID, before the cycle
    except SystemExit:
        bus = None
    if bus is not None and _py("rtd_reset.py", bus, "--serial", u["serial"]) == 0:
        log("recover: ISP reset sent (fast path, no mains cycle)")   # 0x4A answered: no 8 s relay cycle needed
        return cmd_flash(["--unit", n, "--bus", str(bus), "--reason", "rescue", *wm,
                          *(["--any-image"] if any_image else []),
                          *(["--force-ungated"] if ungated else []), *img])
    rc = cmd_power_cycle(["--unit", n])
    if rc:
        return rc
    if bus is None:                         # wedged: EDID silent before, so find it once after power-on
        try:
            bus = _bus(u, wait_s=RECOVER_BUS_WAIT_S)
        except SystemExit:
            # EDID silent even after the cycle (sector 0 / EDID code erased, #71): --bus, else the connector's link
            bus = int(given_bus) if given_bus and given_bus is not True else _conn_bus(u)
            if bus is None:
                raise
            log(f"recover: EDID silent after the relay cycle; bus {bus} = "
                + ("--bus" if given_bus else f"connector {u['connector']}'s ddc link (devices.json)")
                + "; identity from this unit's own relay", "WARN")
    # no safe-window hold in the current firmware (StAwtoSafe retired; 0xF6B0 is the WDT record, #131): flash over ISP
    return cmd_flash(["--unit", n, "--bus", str(bus), "--reason", "rescue", *wm, *(["--any-image"] if any_image else []),
                          *(["--force-ungated"] if ungated else []), *img])


GDCTL_SHOW_S = 3    # `gdctl show` is one D-Bus call (~0.1 s); 3 s = 30x, expiry -> mode refuses, nothing changed
GDCTL_SET_S = 15    # a modeset of 4 outputs takes ~2-3 s; expiry -> reported, layout left as mutter has it


def gdctl_set_args(show: str, target: str, mode: str) -> list[str]:
    """`gdctl set` args that re-apply EVERY logical monitor from `gdctl show` unchanged (position, primary, scale,
    transform, each monitor's current mode) except `target`, which gets `mode` (#52.7). SystemExit if target is absent."""
    head, sep, tail = show.partition("Logical monitors:")
    if not sep:
        raise SystemExit("mode: no 'Logical monitors:' section in gdctl show; nothing done")
    cur, name = {}, None
    lines = [ln.strip("│├└─ ") for ln in head.splitlines()]
    for i, s_ in enumerate(lines):
        if s_.startswith("Monitor "):
            name = s_.split(" ")[1]
        elif s_ == "Current mode" and name and i + 1 < len(lines):
            cur[name] = lines[i + 1]
    blocks, blk = [], None
    for s_ in (ln.strip("│├└─ ") for ln in tail.splitlines()):
        if s_.startswith("Logical monitor #"):
            blk = {"mons": [], "prim": False, "scale": "1.0", "tf": "normal", "pos": None}
            blocks.append(blk)
        elif blk is None:
            continue
        elif s_.startswith("Position:"):
            blk["pos"] = s_.split(":", 1)[1].strip(" ()").replace(" ", "").split(",")
        elif s_.startswith("Scale:"):
            blk["scale"] = s_.split(":", 1)[1].strip()
        elif s_.startswith("Transform:"):
            blk["tf"] = s_.split(":", 1)[1].strip()
        elif s_.startswith("Primary:"):
            blk["prim"] = s_.endswith("yes")
        elif s_.startswith("Monitors:"):
            continue
        elif re.match(r"[A-Za-z]+-[A-Za-z0-9-]+ \(", s_):
            blk["mons"].append(s_.split(" ")[0])
    if not any(target in b_["mons"] for b_ in blocks):
        raise SystemExit(f"mode: {target} is not an active logical monitor in gdctl show; nothing done")
    for b_ in blocks:
        if not b_["mons"] or b_["pos"] is None or any(m not in cur for m in b_["mons"]):
            raise SystemExit(f"mode: cannot read position/mode of logical monitor {b_['mons']}; nothing done")

    def rect(b_, m_):                                   # logical rectangle of a block showing mode string m_
        w, h = (int(v) for v in m_.split("@")[0].split("x"))
        s = float(b_["scale"])
        return int(b_["pos"][0]), int(b_["pos"][1]), w / s, h / s

    tb = next(b_ for b_ in blocks if target in b_["mons"])
    if mode == "off":                                   # drop target's logical monitor, everything else unchanged
        if len(blocks) == 1:
            raise SystemExit(f"mode: {target} is the only logical monitor; nothing done")
        if tb["prim"]:
            raise SystemExit(f"mode: {target} is primary; nothing done")
        rx, ry, rw, _rh = rect(tb, cur[target])
        blocks.remove(tb)
        for b_ in blocks:                               # close the gap: same-row monitors right of it move left
            if int(b_["pos"][1]) == ry and int(b_["pos"][0]) > rx:
                b_["pos"][0] = str(int(int(b_["pos"][0]) - rw))
        target, mode = None, None
    else:
        _, _, w, h = rect(tb, mode)
        ox, oy, ow, oh = rect(tb, cur[target])
        others = [rect(b_, cur[b_["mons"][0]]) for b_ in blocks if b_ is not tb]

        def touch(edge_a, edge_b, lo_a, hi_a, lo_b, hi_b):   # shared edge with overlapping span
            return abs(edge_a - edge_b) < 1 and lo_a < hi_b and lo_b < hi_a
        right = any(touch(bx, ox + ow, by, by + bh, oy, oy + oh) for bx, by, bw, bh in others)
        left = any(touch(bx + bw, ox, by, by + bh, oy, oy + oh) for bx, by, bw, bh in others)
        below = any(touch(by, oy + oh, bx, bx + bw, ox, ox + ow) for bx, by, bw, bh in others)
        above = any(touch(by + bh, oy, bx, bx + bw, ox, ox + ow) for bx, by, bw, bh in others)
        # resize keeping the edge that touches a neighbour (grow or shrink); bbox normalised below
        nx = ox + ow - w if right and not left else ox
        ny = oy + oh - h if below and not above else oy
        overlap = any(nx < bx + bw and bx < nx + w and ny < by + bh and by < ny + h for bx, by, bw, bh in others)
        keep = int(mode.split("x")[0]) / ow
        if overlap and keep >= 1:                       # neighbours on both sides: keep the old footprint by scale
            tb["scale"] = f"{keep:g}"
            nx, ny = ox, oy
        tb["pos"] = [str(round(nx)), str(round(ny))]
        mx = min(int(b_["pos"][0]) for b_ in blocks)    # mutter wants the bounding box at (0,0) ("positions are offset")
        my = min(int(b_["pos"][1]) for b_ in blocks)
        for b_ in blocks:
            b_["pos"] = [str(int(b_["pos"][0]) - mx), str(int(b_["pos"][1]) - my)]
    args = []
    for b_ in blocks:
        args += ["--logical-monitor", *(["--primary"] if b_["prim"] else [])]
        for m in b_["mons"]:
            args += ["--monitor", m, "--mode", mode if m == target else cur[m]]
        args += ["--x", b_["pos"][0], "--y", b_["pos"][1]]
        if float(b_["scale"]) != 1.0:                   # defaults omitted: keeps the old, live-proven command shape
            args += ["--scale", b_["scale"]]
        if b_["tf"] != "normal":
            args += ["--transform", b_["tf"]]
    return args


def _dp_mirror_args(show: str, u: dict, on: bool) -> list[str]:
    """Dan's layout with DP-1 added to (on) or removed from (off) the HDMI connector's logical monitor, at the HDMI mode:
    same slot, same position, nothing else moves (#60 input-switch tests)."""
    hdmi, dp = _units()[u["_n"]]["gdctl"], u["gdctl"]
    cur = re.search(rf"Monitor {re.escape(hdmi)} .*?Current mode\s*\n[│├└─\s]*(\S+@\S+)", show, re.DOTALL)
    if not cur:
        raise SystemExit(f"mode --dp: no current mode for {hdmi}; nothing changed")
    m = cur.group(1)
    alone = re.search(rf"Monitors: \(1\)\s*\n[│├└─\s]*{re.escape(dp)} \(", show)
    if alone:                                         # DP-1 is its own logical monitor (mutter re-adds it on unit 3 hot-plugs)
        args = gdctl_set_args(show, dp, "off")        # drop it, gap closed
        if not on:
            return args
    else:
        args = gdctl_set_args(show, hdmi, m)
    out, k = [], 0
    while k < len(args):                              # drop an existing DP-1 entry first
        if args[k] == "--monitor" and args[k + 1] == dp:
            k += 4; continue
        out.append(args[k]); k += 1
    if on:
        i = out.index(hdmi)
        out[i + 3:i + 3] = ["--monitor", dp, "--mode", m]
    return out


@command("set the host video mode on a unit's connector (keeps the layout); --dp mirror|off: DP-1 mirrored into the HDMI slot",
         args="[--unit N] [--dp] " + "|".join(MODES) + " | --dp mirror|off",
         kind="action")
def cmd_mode(extra: list[str]) -> int:
    n, u = _unit(extra)
    if u.get("input") == "DP" and len(extra) == 1 and extra[0] in ("mirror", "off"):
        show = subprocess.run(["gdctl", "show"], capture_output=True, text=True, timeout=GDCTL_SHOW_S, check=False).stdout
        on = extra[0] == "mirror"
        args = _dp_mirror_args(show, {**u, "_n": n}, on)
        if on:                                        # layout watcher: the mirror is allowed, not mutter's fallback
            _py("desk_layout.py", "mirror", u["gdctl"], _units()[n]["gdctl"])
            _layout_watch()
        log("run: gdctl set (temporary, no keep-changes dialog) " + " ".join(args))
        rc = subprocess.call(["gdctl", "set", *args], timeout=GDCTL_SET_S)
        if not on and rc == 0:
            _py("desk_layout.py", "unmirror")
        return rc
    if len(extra) != 1 or extra[0] not in MODES:
        log(f"mode: one of {', '.join(MODES)}", "ERROR")
        return 2
    try:
        show = subprocess.run(["gdctl", "show"], capture_output=True, text=True, timeout=GDCTL_SHOW_S, check=False)
    except subprocess.TimeoutExpired:
        log(f"mode: gdctl show timed out after {GDCTL_SHOW_S} s; nothing changed", "ERROR")
        return 1
    if show.returncode:
        log(f"mode: gdctl show rc={show.returncode}: {show.stderr.strip()}; nothing changed", "ERROR")
        return 1
    args = gdctl_set_args(show.stdout, u["gdctl"], MODES[extra[0]])
    log("run: gdctl set " + " ".join(args))
    try:
        return subprocess.call(["gdctl", "set", *args], timeout=GDCTL_SET_S)
    except subprocess.TimeoutExpired:
        log(f"mode: gdctl set timed out after {GDCTL_SET_S} s", "ERROR")
        return 1


@command("eyes-free host-mode sweep of a test unit (what works: OK/FRC/GARBLE/NOSUPPORT...), 1080p60 after each; log tmp/logs/mode_sweep.log",
         args="[--unit N] [--dry-run] [--modes WxH@HZ,...] [--label L] [--resume TSV]", kind="action")
def cmd_sweep(extra: list[str]) -> int:
    n, u = _unit(extra)
    opts = [f for f in ("--dry-run",) if _flag(extra, f)] + (["--dp"] if u.get("input") == "DP" else [])   # _unit took --dp
    for flag in ("--modes", "--label", "--resume"):
        v = _opt(extra, flag)
        if v is True:
            raise SystemExit(f"sweep: {flag} needs a value; nothing done")
        if v is not None:
            opts += [flag, v]
    _done(extra, "sweep")
    return _py("mode_sweep.py", "--unit", n, *opts)


@command("backlight on-delay sweep for a filmed video test (docs/bl-delay-sweep.md): per run the TEST knob, ISP reset, sync-log check, "
         "host note; unattended after the START banner; ./tmp/logs/bl_sweep.tsv",
         args="[--unit N] [--values 0,50,100,150,200,300,400] [--runs 3] [--gap-s 8] [--ref active|stream|powerup] [--kind reset|wake] [--camera]", kind="action")
def cmd_bl_sweep(extra: list[str]) -> int:
    _layout_watch()
    n, _u = _unit(extra)
    opts: list[str] = [f for f in ("--camera",) if _flag(extra, f)]
    for flag in ("--values", "--runs", "--gap-s", "--ref", "--kind"):
        v = _opt(extra, flag)
        if v is True:
            raise SystemExit(f"bl-sweep: {flag} needs a value; nothing done")
        if v is not None:
            opts += [flag, v]
    _done(extra, "bl-sweep")
    return _py("bl_sweep.py", "--unit", n, *opts, shield=True)


def _register_steps() -> None:
    """Expose each STEPS entry as a first-class command."""
    for name, (summary, _argv, takes_extra) in STEPS.items():
        if name in COMMANDS:
            continue
        COMMANDS[name] = {
            "summary": summary,
            "args": "[extra args passed through]" if takes_extra else "",
            "kind": "step",
            "fn": functools.partial(run_step, name),
        }


_register_steps()


def usage() -> int:
    print(__doc__.split("Scaffold usage:")[0].rstrip())
    print("\nUsage: ./dev.py <command> [args]\n")
    # Iterate the kinds actually present, ordered - a hardcoded list silently
    # drops any new kind from --help (selftest catches this).
    order = ["aggregate", "step", "action", "meta"]
    kinds = sorted({m["kind"] for m in COMMANDS.values()},
                   key=lambda k: (order.index(k) if k in order else len(order), k))
    for kind in kinds:
        group = {n: m for n, m in COMMANDS.items() if m["kind"] == kind}
        if not group:
            continue
        print(f"  {kind}:")
        for name, meta in sorted(group.items()):
            print(f"    {name:<12} {meta['summary']}")
        print()
    print(f"Log: {LOG.relative_to(REPO)}   JSON help: ./dev.py describe")
    return 2


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "help"):
        return usage()
    name, *extra = argv
    meta = COMMANDS.get(name)
    if meta is None:
        print(f"unknown command: {name!r} — try ./dev.py describe", file=sys.stderr)
        return 2
    # #72: an action's --help must never reach its handler (build --help built and repointed last.txt)
    if meta["kind"] != "step" and any(a in ("-h", "--help") for a in extra):
        print(f"./dev.py {name} {meta.get('args', '')}".rstrip() + f"\n  {meta['summary']}")
        return 0
    _CMD[:] = [name, *extra]
    rc = 1
    try:
        rc = meta["fn"](extra)
    finally:
        if _UNIT_HELD:                      # the end line in the unit's event file; the kernel drops the flock at exit anyway
            import unit_flock
            unit_flock.release_all(rc)
    return 0 if rc == SKIPPED else rc


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _on_sigterm)
    sys.exit(main())
