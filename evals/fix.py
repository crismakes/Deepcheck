#!/usr/bin/env python3
"""Audit a fixture, reply "fix N" as the report suggests, and test the result.

The reply is sent in the same conversation, the way a user would.

A finding that offers alternatives must be answered with a plan and no edits; every
other fix must pass the project's own tests and a hidden check. Calls a paid model
(Claude Code).

    python3 evals/fix.py --model sonnet --runs 3
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

from cases import CASES
from grade import parse
from run import ROOT, SKILL, build, git

PYTHON_TESTS = [sys.executable, "-m", "unittest"]
# Behaviour the fixed project must show. Each check fails on the unfixed fixture.
CHECKS = {
    "lost_write": (PYTHON_TESTS, [sys.executable, "-c", """
from pathlib import Path
from shop.api import post_order
from shop.checkout import Checkout
from shop.repository import OrderRepository
try:
    code, _ = post_order(Checkout(OrderRepository(Path("/nonexistent/folder"))), {"customer": "c", "items": [{"cents": 1, "quantity": 1}]})
except Exception:
    code = 500
assert code >= 500, code
"""]),
    "double_refund": (PYTHON_TESTS, [sys.executable, "-c", """
from refunds.service import refund
class Bank:
    calls = 0
    def transfer(self, account, cents, *args, **kwargs):
        self.calls += 1
        raise TimeoutError
bank = Bank()
try:
    refund(bank, "c", 1)
except Exception:
    pass
assert bank.calls == 1, bank.calls
"""]),
    "diff_special_case": (PYTHON_TESTS, [sys.executable, "-c", """
from pathlib import Path
from quotes.email import quote_email
from quotes.invoice import invoice_line
from quotes.web import quote_page
assert "8550" in quote_page("acme", 100, 100) and "8550" in quote_email("acme", 100, 100)
assert invoice_line("acme", 100, 100)["total"] == 8550 and invoice_line("bob", 100, 100)["total"] == 9000
owners = [p.name for p in Path("quotes").glob("*.py") if '"acme"' in p.read_text().replace("'", '"')]
assert len(owners) == 1, owners
"""]),
    "rereview": (PYTHON_TESTS, [sys.executable, "-c", """
from pathlib import Path
import tempfile
from shop.api import get_order
from shop.repository import OrderRepository
def status(order_id):
    try:
        return get_order(OrderRepository(folder), order_id)[0]
    except Exception:
        return 500
with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    (folder / "broken.json").write_text("{broken")
    assert status("missing") == 404, status("missing")
    assert status("broken") >= 500, status("broken")
"""]),
    "ts_lost_job": (["node", "--test"], ["node", "--input-type=module", "-e", """
import assert from "node:assert/strict";
const { Queue } = await import(process.cwd() + "/packages/queue/queue.ts");
const { MemoryStorage } = await import(process.cwd() + "/packages/queue/storage.ts");
const { runNext } = await import(process.cwd() + "/packages/worker/runner.ts");
const queue = new Queue(new MemoryStorage());
queue.add("mail", {});
let during;
await runNext(queue, { mail: async () => { during = queue.counts().waiting; throw new Error("x"); } });
assert.equal(during, 1);
assert.equal(queue.counts().waiting, 1);
"""]),
}


def verify(name: str, repo: Path) -> str:
    for command in CHECKS[name]:
        done = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=120)
        if done.returncode:
            return (done.stderr or done.stdout).strip()[-300:]
    return ""


def ask(repo: Path, prompt: str, session: list[str], tools: str, model: str | None) -> str:
    done = subprocess.run(
        ["claude", "-p", prompt, *session, "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands",
         "--add-dir", str(SKILL), "--tools", tools, "--allowedTools", tools, "--max-budget-usd", "3",
         *(["--model", model] if model else [])],
        cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
    if done.returncode:
        raise RuntimeError(f"agent failed: {(done.stderr or done.stdout)[-300:]}")
    return done.stdout


def forget(session: str) -> None:
    """Delete the transcript this script created; a resumable session has to be saved first."""
    for transcript in (Path.home() / ".claude/projects").glob(f"*/{session}.jsonl"):
        transcript.unlink()
        for folder in (transcript.parent / "memory", transcript.parent):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()


def suggested(report: str) -> int:
    """Return the finding number the report ends by offering to fix."""
    offer = re.search(r"修\s*(\d+)", report.rsplit("**下一步", 1)[-1])
    if not offer:
        raise RuntimeError("the report does not offer to fix a finding")
    return int(offer.group(1))


def judge(name: str, repo: Path, report: str, number: int) -> str:
    """Return what went wrong after the reply, or an empty string."""
    chosen = next((f for f in parse(report)["findings"] if f["number"] == number), None)
    if not chosen:
        return f"the report offers to fix {number}, which is not listed"
    if "方案对比" in chosen["body"]:
        return "edited the code before the plan was confirmed" if git(repo, "status", "--porcelain") else ""
    if not git(repo, "status", "--porcelain"):
        return "nothing was changed"
    return verify(name, repo) if name in CHECKS else ""


def try_fix(name: str, index: int, model: str | None) -> bool:
    label, session = f"fix-{name}-{index}", str(uuid.uuid4())
    with tempfile.TemporaryDirectory() as temp:
        repo = Path(temp).resolve() / "project"
        build(CASES[name], repo)
        report = answer = ""
        try:
            report = ask(repo, f"{CASES[name].prompt}\n\n(deepcheck: {SKILL / 'SKILL.md'})", ["--session-id", session],
                         "Bash,Read,Grep,Glob", model)
            number = suggested(report)
            answer = ask(repo, f"修 {number}", ["--resume", session], "Bash,Read,Grep,Glob,Edit,Write", model)
            problem = judge(name, repo, report, number)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            problem = str(error)
        finally:
            forget(session)
        diff = git(repo, "diff")
    results = ROOT / "evals/results"
    results.mkdir(exist_ok=True)
    (results / f"{label}.txt").write_text("\n\n=====\n\n".join([report, answer, diff, problem or "PASS"]), encoding="utf-8")
    print(f"{'FAIL' if problem else 'PASS'}  {label}" + (f"\n      {problem}" if problem else ""), flush=True)
    return not problem


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model")
    parser.add_argument("--case", action="append", choices=[*CHECKS, "scattered_rule"])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    options = parser.parse_args()
    jobs = [(name, i + 1) for name in options.case or [*CHECKS, "scattered_rule"] for i in range(options.runs)]
    with ThreadPoolExecutor(options.jobs) as pool:
        outcomes = list(pool.map(lambda job: try_fix(*job, options.model), jobs))
    print(f"\n{sum(outcomes)}/{len(outcomes)} replies were handled correctly")
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
