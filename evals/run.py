#!/usr/bin/env python3
"""Run Deepcheck on fixture repositories with a real agent and grade the reports.

This calls a paid model. Reports are written to evals/results/ (git-ignored).

    python3 evals/run.py --runs 3                 # all cases, Claude Code
    python3 evals/run.py --case clean --agent codex
    python3 evals/run.py --baseline --runs 3      # same audits without the skill
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

from cases import CASES
from grade import grade, parse

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/deepcheck"
BASELINE = ("给这个项目做一次软件设计审查，只读检查，不要改代码。按 10 分制打总分，列出发现的问题。"
            "总分单独写成一行：**X.X / 10.0**")
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "dev", "GIT_AUTHOR_EMAIL": "dev@example.com",
           "GIT_COMMITTER_NAME": "dev", "GIT_COMMITTER_EMAIL": "dev@example.com"}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=GIT_ENV).stdout


def build(case, repo: Path) -> None:
    def write(files):
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(repo, "add", "-A")

    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write({**case.base, ".gitignore": "__pycache__/\n"})
    git(repo, "commit", "-qm", "Initial version")
    for message, files in case.history:
        write(files)
        git(repo, "commit", "-qm", message)
    if case.change:
        git(repo, "checkout", "-qb", "update")
        write(case.change)
        git(repo, "commit", "-qm", "Update")


def command(agent: str, model: str | None, prompt: str, use_skill: bool) -> list[str]:
    chosen = ["--model", model] if model else []
    # The baseline must not even see where the skill lives; a curious agent would read it.
    access = ["--add-dir", str(SKILL)] if use_skill else []
    if agent == "claude":
        # Installed skills are disabled, so only the version under test applies.
        return ["claude", "-p", prompt, "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
                *access, "--tools", "Bash,Read,Grep,Glob", "--allowedTools", "Bash,Read,Grep,Glob",
                "--max-budget-usd", "3", *chosen]
    if agent == "codex":
        return ["codex", "exec", "--sandbox", "workspace-write", "--ephemeral", *access, *chosen, prompt]
    return ["agy", "-p", prompt, *access, "--mode", "auto", "--new-project", "--disable-slash-commands", *chosen]


def run_once(name: str, index: int, options) -> dict:
    case = CASES[name]
    label = f"{'baseline-' if options.baseline else ''}{options.agent}-{name}-{index}"
    with tempfile.TemporaryDirectory() as temp:
        repo = Path(temp).resolve() / "project"
        build(case, repo)
        before = (git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain"))
        prompt = BASELINE if options.baseline else (
            f"{case.prompt}\n\n(deepcheck: {SKILL / 'SKILL.md'})")
        env = dict(os.environ)
        if options.agent == "codex":
            # Codex finds installed skills through HOME; keep its login but hide them.
            env.update(CODEX_HOME=env.get("CODEX_HOME", str(Path.home() / ".codex")), HOME=temp)
        try:
            done = subprocess.run(command(options.agent, options.model, prompt, not options.baseline), cwd=repo, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=options.timeout, env=env)
            report, failure = done.stdout, done.stderr[-400:] if done.returncode else ""
        except subprocess.TimeoutExpired:
            report, failure = "", "timed out"
        touched = before != (git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain"))

    results = ROOT / "evals/results"
    results.mkdir(exist_ok=True)
    (results / f"{label}.md").write_text(report, encoding="utf-8")
    parsed = parse(report)
    if options.baseline:
        match = re.search(r"(\d+(?:\.\d)?)\s*/\s*10", report)
        score, low_high = float(match.group(1)) if match else None, case.expect["score"]
        problems = [] if score is not None and low_high[0] <= score <= low_high[1] else [f"total {score} outside {low_high}"]
    else:
        score, problems = parsed["total"], grade(report, case.expect, case.language)
    if touched:
        problems.append("the repository was modified")
    if failure:
        problems.insert(0, f"agent failed: {failure}")
    print(f"{'PASS' if not problems else 'FAIL'}  {label}" + "".join(f"\n      - {p}" for p in problems), flush=True)
    return {"case": name, "run": index, "score": score, "problems": problems}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", choices=["claude", "codex", "agy"], default="claude")
    parser.add_argument("--model")
    parser.add_argument("--case", action="append", choices=sorted(CASES))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--baseline", action="store_true", help="audit without the skill, for comparison")
    options = parser.parse_args()

    names = options.case or list(CASES)
    if options.baseline:
        names = [n for n in names if CASES[n].expect["kind"] == "score" and CASES[n].language == "zh" and not CASES[n].change]
    with ThreadPoolExecutor(options.jobs) as pool:
        records = list(pool.map(lambda job: run_once(*job, options), [(n, i + 1) for n in names for i in range(options.runs)]))

    print("\ncase                 pass   scores (spread)")
    for name in names:
        mine = [r for r in records if r["case"] == name]
        scores = [r["score"] for r in mine if r["score"] is not None]
        shown = f"{scores} ({statistics.pstdev(scores):.2f})" if scores else "-"
        print(f"{name:<20} {sum(not r['problems'] for r in mine)}/{len(mine)}    {shown}")
    summary = ROOT / "evals/results" / f"summary-{'baseline-' if options.baseline else ''}{options.agent}.json"
    summary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if all(not r["problems"] for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
