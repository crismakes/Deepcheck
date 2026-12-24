#!/usr/bin/env python3
"""Read-only repository scope, baseline, and hotspot probe for Deepcheck."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def detect_default_branch(repo: Path) -> str | None:
    sym = run_git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if sym.returncode == 0 and sym.stdout.strip():
        candidate = sym.stdout.strip()
        short = candidate.split("/", 1)[1] if "/" in candidate else candidate
        for ref in (short, candidate):
            if run_git(repo, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
                return ref
    for ref in ("main", "master", "develop", "origin/main", "origin/master"):
        if run_git(repo, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
            return ref
    return None


def probe_non_git(repo: Path, subpath: str | None) -> int:
    target = (repo / subpath) if subpath else repo
    print(f"repo: {repo.resolve()}")
    print("git: false")
    print(f"suggested_mode: {'module' if subpath else 'audit'}")
    if not target.exists():
        print(f"error: target path not found: {target}")
        return 1
    entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir() if not p.name.startswith("."))
    print(f"target_entries ({len(entries)}): " + ", ".join(entries[:30]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only git baseline and hotspot probe.")
    parser.add_argument("--repo", default=".", help="Repository or directory path (default: .)")
    parser.add_argument("--path", default=None, help="Optional module/file subpath to focus on")
    parser.add_argument("--base", default=None, help="Explicit git base ref for diff mode")
    parser.add_argument("--commits", type=int, default=40, help="Commit window for hotspot ranking (default: 40)")
    parser.add_argument("--top", type=int, default=15, help="Max hotspot files to list (default: 15)")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not repo.exists():
        print(f"error: path does not exist: {repo}", file=sys.stderr)
        return 1

    inside = run_git(repo, "rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return probe_non_git(repo, args.path)

    root = Path(run_git(repo, "rev-parse", "--show-toplevel").stdout.strip())
    branch = run_git(repo, "branch", "--show-current").stdout.strip() or "(detached)"
    head = run_git(repo, "rev-parse", "--short", "HEAD").stdout.strip() or "(no-commit)"
    default_branch = detect_default_branch(root)
    base_ref = args.base or default_branch

    status_out = run_git(root, "status", "--porcelain").stdout.splitlines()
    staged = sum(1 for line in status_out if len(line) >= 2 and line[0] not in (" ", "?"))
    unstaged = sum(1 for line in status_out if len(line) >= 2 and line[1] not in (" ", "?"))
    untracked = sum(1 for line in status_out if line.startswith("??"))
    dirty = bool(status_out)

    merge_base = None
    branch_diff_files: list[str] = []
    if base_ref and head != "(no-commit)":
        mb = run_git(root, "merge-base", base_ref, "HEAD")
        if mb.returncode == 0 and mb.stdout.strip():
            merge_base = mb.stdout.strip()[:12]
            diff_args = ["diff", "--name-only", f"{merge_base}...HEAD"]
            if args.path:
                diff_args.extend(["--", args.path])
            branch_diff_files = [
                line for line in run_git(root, *diff_args).stdout.splitlines() if line.strip()
            ]

    if args.path:
        suggested_mode = "module"
    elif args.base or dirty or (default_branch and branch not in (default_branch, "(detached)") and branch_diff_files):
        suggested_mode = "diff"
    else:
        suggested_mode = "audit"

    print(f"repo: {root}")
    print(f"branch: {branch} @ {head}")
    print(f"default_branch: {default_branch or 'unknown'}")
    print(f"working_tree: {'dirty' if dirty else 'clean'} (staged={staged}, unstaged={unstaged}, untracked={untracked})")
    print(f"suggested_mode: {suggested_mode}")

    if args.path:
        print(f"target_path: {args.path}")

    if merge_base:
        print(f"merge_base({base_ref}...HEAD): {merge_base} ({len(branch_diff_files)} changed files)")
        if branch_diff_files:
            stat_args = ["diff", "--stat=100,80", f"{merge_base}...HEAD"]
            if args.path:
                stat_args.extend(["--", args.path])
            stat_lines = run_git(root, *stat_args).stdout.splitlines()
            print("branch_diff_stat:")
            for line in stat_lines[:25]:
                print(f"  {line}")
            if len(stat_lines) > 25:
                print(f"  ... ({len(stat_lines) - 25} more lines)")

    if dirty:
        print("working_tree_changes:")
        for line in status_out[:25]:
            print(f"  {line}")
        if len(status_out) > 25:
            print(f"  ... ({len(status_out) - 25} more lines)")

    log_args = ["log", "-n", str(max(1, args.commits)), "--pretty=format:", "--name-only"]
    if args.path:
        log_args.extend(["--", args.path])
    log_out = run_git(root, *log_args)
    if log_out.returncode == 0:
        counts = Counter(line.strip() for line in log_out.stdout.splitlines() if line.strip())
        if counts:
            print(f"hotspots (last {args.commits} commits, top {args.top}):")
            for file_path, count in counts.most_common(args.top):
                print(f"  {count:>3}  {file_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
