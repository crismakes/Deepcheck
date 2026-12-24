#!/usr/bin/env python3
"""Read-only repository scope, baseline, and hotspot probe for Deepcheck.

Exit codes: 0 = scope is reliable, 2 = bad input or unusable baseline. On failure
nothing is guessed: the reason goes to stderr so the caller can correct the input.
"""

from __future__ import annotations

import argparse
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import sys

MAX_LINES = 25
REDIRECTS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_NAMESPACE"}
# Files that change often without telling us anything about design.
NOISE = re.compile(
    r"(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|Cargo\.lock|poetry\.lock|uv\.lock|Gemfile\.lock|"
    r"composer\.lock|go\.sum|Podfile\.lock|Package\.resolved|LICENSE|\.gitignore)$"
    r"|(^|/)(i18n|locales?|[\w-]+\.lproj)/.*\.(json|strings|ya?ml|po|xcstrings)$"
    r"|\.(md|rst|txt|png|jpe?g|gif|svg|webp|avif|ico|icns|pdf|mp4|mov|woff2?|ttf|snap)$",
    re.IGNORECASE,
)


class ProbeError(Exception):
    """The requested scope cannot be determined reliably."""


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # Inherited variables such as GIT_DIR (set inside git hooks) would redirect us to another repository.
    env = {k: v for k, v in os.environ.items() if k not in REDIRECTS}
    env.update(GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(repo), *args],
            capture_output=True, encoding="utf-8", errors="replace", env=env, check=False,
        )
    except FileNotFoundError:
        raise ProbeError("git executable not found; install git or review the files directly") from None


def git_lines(repo: Path, *args: str) -> list[str]:
    result = run_git(repo, *args)
    if result.returncode != 0:
        raise ProbeError(f"git {args[0]} failed: {result.stderr.strip()}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def resolve_commit(root: Path, ref: str) -> str | None:
    if ref.startswith("-"):
        return None
    result = run_git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def merge_base(root: Path, left: str, right: str) -> str | None:
    result = run_git(root, "merge-base", left, right)
    return result.stdout.strip() if result.returncode == 0 else None


def default_branch_refs(root: Path) -> tuple[str | None, list[str]]:
    """Return the default branch name and its existing refs (remote first)."""
    head = run_git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").stdout.strip()
    # origin/HEAD can dangle after the default branch was renamed, so the usual names stay as fallback.
    named = [head.split("/", 1)[1]] if "/" in head else []
    for name in [*named, "main", "master", "develop"]:
        refs = [
            short for short, full in ((f"origin/{name}", f"refs/remotes/origin/{name}"), (name, f"refs/heads/{name}"))
            if resolve_commit(root, full)
        ]
        if refs:
            return name, refs
    return None, []


def nearest_base(root: Path, refs: list[str]) -> tuple[str | None, str | None]:
    """Pick the ref whose merge-base is closest to HEAD.

    A stale local main would drag already-merged work into the diff; a stale
    origin/main would drag in local main's unpushed work. The later fork point
    avoids both.
    """
    best_ref, best = None, None
    for ref in refs:
        candidate = merge_base(root, ref, "HEAD")
        if candidate and (best is None or (candidate != best and merge_base(root, best, candidate) == best)):
            best_ref, best = ref, candidate
    return best_ref, best


def explicit_base(root: Path, spec: str) -> tuple[str, str, str]:
    """Parse --base into (label, start commit, end commit) with the meaning `git diff` gives it.

    A..B compares the two ends; A...B and a single ref compare against the fork point.
    """
    match = re.fullmatch(r"(.*?)(\.{2,3})(.*)", spec)
    left, dots, right = (match.group(1) or "HEAD", match.group(2), match.group(3) or "HEAD") if match else (spec, "...", "HEAD")
    commits = []
    for ref in (left, right):
        commit = resolve_commit(root, ref)
        if not commit:
            raise ProbeError(f"--base: cannot resolve '{ref}' to a commit (fetch it or check the spelling)")
        commits.append(commit)
    label = f"{left}{dots}{right}"
    if dots == "..":
        return f"diff({label})", commits[0], commits[1]
    fork = merge_base(root, *commits)
    if not fork:
        raise ProbeError(f"--base: no common ancestor between '{left}' and '{right}' (shallow clone or unrelated history)")
    return f"merge_base({label})", fork, commits[1]


def locate_path(root: Path, start: Path, raw: str) -> str:
    """Turn a user path into a root-relative one: relative to --repo first, then to the root."""
    tried = []
    for anchor in dict.fromkeys((start, root)):
        absolute = Path(os.path.normpath(anchor / raw))
        # Resolve the parent only, so a tracked symlink keeps its own name.
        absolute = absolute.parent.resolve() / absolute.name
        try:
            relative = absolute.relative_to(root).as_posix()
        except ValueError:
            continue
        tried.append(relative)
        if absolute.exists():
            return relative
    for relative in tried:  # deleted on this branch, but still reviewable
        if run_git(root, "log", "-1", "--format=%h", "--", f":(literal){relative}").stdout.strip():
            return relative
    raise ProbeError(f"--path: '{raw}' does not exist in {root}")


def print_block(title: str, lines: list[str]) -> None:
    print(f"{title}:")
    for line in lines[:MAX_LINES]:
        print(f"  {line}")
    if len(lines) > MAX_LINES:
        print(f"  ... ({len(lines) - MAX_LINES} more lines)")


def print_hotspots(root: Path, pathspec: list[str], commits: int, top: int) -> None:
    touched = git_lines(root, "log", "-n", str(commits), "--pretty=format:", "--name-only", *pathspec)
    counts = Counter(path for path in touched if os.path.lexists(root / path))
    signal = Counter({path: count for path, count in counts.items() if not NOISE.search(path)})
    ranked = signal or counts  # a docs-only repository still deserves a ranking
    if not ranked:
        print("hotspots: none")
        return
    skipped = "deleted files and docs/locale/lock/asset noise" if signal else "deleted files"
    print(f"hotspots (last {commits} commits, top {top}, {skipped} skipped):")
    for path, count in ranked.most_common(top):
        print(f"  {count:>3}  {path}")
    if max(ranked.values()) < 3:
        print("hotspot_signal: weak (too little history; pick core flows from entry points instead)")


def probe_plain_directory(start: Path, raw_path: str | None) -> None:
    target = (start / raw_path).resolve() if raw_path else start
    if target != start and start not in target.parents:
        raise ProbeError(f"--path: '{raw_path}' is outside {start}")
    if not target.exists():
        raise ProbeError(f"--path: '{raw_path}' does not exist in {start}")
    print(f"repo: {start}")
    print("git: false")
    if target == start:
        raw_path = None
    print(f"suggested_mode: {'module' if raw_path else 'audit'}")
    if raw_path:
        print(f"target_path: {raw_path}")
    if target.is_dir():
        entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir() if not p.name.startswith("."))
        print(f"target_entries ({len(entries)}): " + ", ".join(entries[:30]))
    print("hotspot_signal: none (no git history; pick core flows from entry points instead)")


def probe_repository(root: Path, start: Path, args: argparse.Namespace) -> None:
    path = locate_path(root, start, args.path) if args.path else None
    if path == ".":
        path = None
    pathspec = ["--", f":(literal){path}"] if path else []
    has_commit = resolve_commit(root, "HEAD") is not None
    branch = run_git(root, "branch", "--show-current").stdout.strip()
    default, refs = default_branch_refs(root)

    base_label, fork, end = None, None, "HEAD"
    if args.base:
        base_label, fork, end = explicit_base(root, args.base)
    elif has_commit and refs:
        # On the default branch itself, compare only against the remote copy.
        on_default = branch == default
        ref, fork = nearest_base(root, [r for r in refs if not (on_default and r == default)])
        base_label = f"merge_base({ref}...HEAD)"

    changed = git_lines(root, "diff", "--name-only", fork, end, *pathspec) if fork else []
    status = git_lines(root, "status", "--porcelain", *pathspec)
    staged = sum(line[0] not in " ?" for line in status)
    unstaged = sum(line[1] not in " ?" for line in status)
    untracked = sum(line.startswith("??") for line in status)

    # Committed work on the default branch is reported but does not turn an audit into a diff.
    if args.base:
        mode = "diff"
    elif path:
        mode = "module"
    elif status or (changed and branch != default):
        mode = "diff"
    else:
        mode = "audit"

    head = run_git(root, "rev-parse", "--short", "HEAD").stdout.strip() if has_commit else "(no-commit)"
    print(f"repo: {root}")
    print(f"branch: {branch or '(detached)'} @ {head}")
    print(f"default_branch: {default or 'unknown'}")
    print(f"working_tree: {'dirty' if status else 'clean'} (staged={staged}, unstaged={unstaged}, untracked={untracked})")
    print(f"suggested_mode: {mode}")
    if path:
        print(f"target_path: {path}")
    if run_git(root, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        print("shallow_clone: true (history and hotspots are incomplete)")

    if fork:
        print(f"{base_label}: {fork[:12]} ({len(changed)} changed files)")
        if branch == default and not args.base and changed:
            print(f"unpushed_on_default: {len(git_lines(root, 'rev-list', f'{fork}..HEAD'))} commits")
        if changed:
            print_block("diff_stat", git_lines(root, "diff", "--stat=100,80", fork, end, *pathspec))
    elif has_commit and branch != default:
        print("merge_base: unknown (no usable default branch; pass --base before reviewing a diff)")

    if status:
        print_block("working_tree_changes", status)
    if has_commit:
        print_hotspots(root, pathspec, args.commits, args.top)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only git baseline and hotspot probe.")
    parser.add_argument("--repo", default=".", help="Repository, directory, or single file (default: .)")
    parser.add_argument("--path", help="Module/file to focus on, relative to --repo or to the repository root")
    parser.add_argument("--base", help="Diff baseline: a ref, or a range such as v1.2.0...HEAD")
    parser.add_argument("--commits", type=positive_int, default=40, help="Commit window for hotspots (default: 40)")
    parser.add_argument("--top", type=positive_int, default=15, help="Max hotspot files to list (default: 15)")
    args = parser.parse_args()

    try:
        start = Path(args.repo).resolve()
        if not start.exists():
            raise ProbeError(f"--repo: path does not exist: {start}")
        if start.is_file():
            if args.path:
                raise ProbeError("--repo is a file, so --path cannot be combined with it")
            start, args.path = start.parent, start.name

        top = run_git(start, "rev-parse", "--show-toplevel")
        if top.returncode == 0:
            probe_repository(Path(top.stdout.strip()).resolve(), start, args)
        elif "not a git repository" in top.stderr:
            if args.base:
                raise ProbeError("--base needs a git repository")
            probe_plain_directory(start, args.path)
        else:  # e.g. dubious ownership or a bare repository
            raise ProbeError(f"git cannot read {start}: {top.stderr.strip()}")
    except ProbeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
