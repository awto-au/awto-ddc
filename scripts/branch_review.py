#!/usr/bin/env python3
"""Read-only inventory of every branch, worktree and open PR against origin/main.

usage: branch_review.py [--base origin/main] [--json FILE] [--apply] [--keep NAME ...]
- Per branch (local and origin): '+' commits (git cherry), last commit date, issue refs, paths touched
  by the '+' commits, kind (fw = touches fw/ or re/, host otherwise), worktree + dirty count, open PR.
- Per worktree without a branch (detached): same, keyed by HEAD.
- --apply: delete (local + origin, via gh_claudia) every branch with no '+' commit on either side that is not
  main / working-base / checked out in a worktree / --keep. Worktrees: worktree_sweep.py.
Log: ./tmp/logs/branch_review.log
"""
import argparse
import json
import re
import subprocess
import sys

from _log import log_line
from _repo import repo_root

ROOT = repo_root()
LOG = ROOT / "tmp/logs/branch_review.log"
FW_PREFIXES = ("fw/", "re/")
GH = "/mnt/2tb/git/awto-dan/scripts/gh_claudia.py"
ALWAYS = {"main", "working-base", "wb-p14ui"}
ISSUE = re.compile(r"#(\d{2,4})\b")


def log(msg: str) -> None:
    log_line(msg, LOG, stamp_stdout=False)


def git(*a: str, cwd=ROOT) -> str:
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=False)  # rc ignored: callers treat empty stdout as no data
    return r.stdout


def worktrees() -> list[dict]:
    out, cur = [], {}
    for line in git("worktree", "list", "--porcelain").splitlines() + [""]:
        if not line:
            if cur:
                out.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v
    return out


def dirty(path: str) -> tuple[int, int]:
    """(tracked changes, untracked outside tmp/)."""
    tracked = untracked = 0
    for ln in git("status", "--porcelain", cwd=path).splitlines():
        if ln.startswith("??"):
            untracked += not ln[3:].startswith("tmp/")
        else:
            tracked += 1
    return tracked, untracked


def review(ref: str, base: str) -> dict:
    cherry = git("cherry", "-v", base, ref).splitlines()
    plus = [ln[2:] for ln in cherry if ln.startswith("+")]
    minus = sum(ln.startswith("-") for ln in cherry)
    paths: set[str] = set()
    for c in plus:
        sha = c.split()[0]
        paths.update(p for p in git("show", "--name-only", "--format=", sha).splitlines() if p)
    issues = sorted({int(n) for c in plus for n in ISSUE.findall(c)})
    return {
        "ref": ref,
        "date": git("log", "-1", "--format=%cs", ref).strip(),
        "plus": plus,
        "minus": minus,
        "issues": issues,
        "kind": ("fw" if any(p.startswith(FW_PREFIXES) for p in paths) else "host") if plus else "-",
        "paths": sorted(paths),
    }


def prs() -> dict[str, int]:
    r = subprocess.run(["gh", "pr", "list", "--repo", "awto-au/awto-ddc", "--state", "open",
                        "--json", "number,headRefName"], capture_output=True, text=True, check=False)  # rc ignored: gh missing/unauthenticated = no PRs shown
    return {p["headRefName"]: p["number"] for p in json.loads(r.stdout or "[]")}


def apply(rows: list[dict], keep: set[str]) -> None:
    for r in rows:
        if (not r["local"] and not r["remote"]) or r["plus"] or r.get("remote_review", {}).get("plus") \
                or r["worktree"] or r["name"] in keep:
            continue
        for where, args in (("remote", ("push", "origin", "--delete", r["name"])),
                            ("local", ("branch", "-D", r["name"]))):
            if not r[where]:
                continue
            p = subprocess.run([GH, "git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
            log(f"delete {where} {r['name']}: {'ok' if p.returncode == 0 else 'FAILED ' + p.stderr.strip()}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--json", default=str(ROOT / "tmp/branch_review.json"))
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--keep", nargs="*", default=[])
    a = ap.parse_args()
    local = set(git("for-each-ref", "--format=%(refname:short)", "refs/heads").split())
    remote = {r.removeprefix("origin/") for r in
              git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin").split()} - {"HEAD", "origin"}
    pr = prs()
    wt_by_branch, detached = {}, []
    for w in worktrees():
        br = w.get("branch", "").removeprefix("refs/heads/")
        info = {"path": w["worktree"], "locked": "locked" in w, "dirty": dirty(w["worktree"])}
        if br:
            wt_by_branch[br] = info
        else:
            detached.append(info | {"head": w["HEAD"]})
    rows = []
    for name in sorted((local | remote) - {"main"}):
        ref = name if name in local else f"origin/{name}"
        row = {"name": name, "local": name in local, "remote": name in remote,
               "worktree": wt_by_branch.get(name), "pr": pr.get(name)} | review(ref, a.base)
        if name in local and name in remote:
            row["unpushed"] = git("rev-list", "--count", f"origin/{name}..{name}").strip()
            row["remote_only"] = git("rev-list", "--count", f"{name}..origin/{name}").strip()
            if row["remote_only"] != "0":
                row["remote_review"] = review(f"origin/{name}", a.base)
        rows.append(row)
    for d in detached:
        rows.append({"name": f"(detached) {d['path']}", "local": False, "remote": False, "worktree": d,
                     "pr": None} | review(d["head"], a.base))
    for r in rows:
        wt = r["worktree"]
        wts = f" wt={wt['path']} dirty={wt['dirty']}{' locked' if wt['locked'] else ''}" if wt else ""
        log(f"{r['name']} +{len(r['plus'])} -{r['minus']} {r['kind']} {r['date']} issues={r['issues']}"
            f" pr={r['pr']}{wts}")
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    log(f"{len(rows)} rows -> {a.json}")
    if a.apply:
        apply(rows, ALWAYS | set(a.keep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
