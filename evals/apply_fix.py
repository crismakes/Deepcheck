#!/usr/bin/env python3
"""Paste the first AI fix prompt of each saved report into a fresh agent and test the result.

Run `run.py` first. The fixing agent sees only the prompt, never the report or the
hidden check below. Calls a paid model (Claude Code).

    python3 evals/apply_fix.py --model sonnet
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from cases import CASES
from grade import parse
from run import ROOT, build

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


def fix_prompt(report: str) -> str | None:
    """Return the first finding's prompt: the text between its backticks, or all of it if unquoted."""
    findings = parse(report)["findings"]
    if not findings:
        return None
    found = re.search(r"(?:修复口令|AI Fix Prompt)[*\s:：]*(.+?)(?=\n- \*\*|\Z)", findings[0]["body"], re.DOTALL)
    if not found:
        return None
    text = found.group(1).strip()
    fence = re.match(r"`+", text)
    # A longer or fenced quote may contain single backticks, so close with the same run it opened with.
    quoted = re.match(rf"{fence.group()}(?:text\n)?(.+?)(?<!`){fence.group()}(?!`)", text, re.DOTALL) if fence else None
    return (quoted.group(1) if quoted else text).strip()


def verify(name: str, repo: Path) -> str:
    for command in CHECKS[name]:
        done = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=120)
        if done.returncode:
            return (done.stderr or done.stdout).strip()[-300:]
    return ""


def try_fix(path: Path, model: str | None) -> bool:
    name = path.stem.split("-", 1)[1].rsplit("-", 1)[0]
    prompt = fix_prompt(path.read_text(encoding="utf-8"))
    if not prompt:
        print(f"FAIL  {path.stem}: no fix prompt found")
        return False
    with tempfile.TemporaryDirectory() as temp:
        repo = Path(temp).resolve() / "project"
        build(CASES[name], repo)
        assert verify(name, repo), f"{name}: the check must fail before the fix"
        command = ["claude", "-p", prompt, "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands",
                   "--no-session-persistence", "--tools", "Bash,Read,Grep,Glob,Edit,Write",
                   "--allowedTools", "Bash,Read,Grep,Glob,Edit,Write", "--max-budget-usd", "3"]
        done = subprocess.run(command + (["--model", model] if model else []), cwd=repo, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=900)
        problem = verify(name, repo)
        path.with_suffix(".fix.txt").write_text(f"{prompt}\n\n---\n\n{done.stdout}\n\n---\n\n{problem or 'PASS'}\n", encoding="utf-8")
    print(f"{'FAIL' if problem else 'PASS'}  {path.stem}" + (f"\n      {problem}" if problem else ""), flush=True)
    return not problem


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reports", choices=["claude", "codex", "agy"], default="claude", help="whose saved reports to use")
    parser.add_argument("--model")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    reports = [p for p in sorted((ROOT / "evals/results").glob(f"{options.reports}-*.md"))
               if p.stem.split("-", 1)[1].rsplit("-", 1)[0] in CHECKS]
    with ThreadPoolExecutor(options.jobs) as pool:
        outcomes = list(pool.map(lambda path: try_fix(path, options.model), reports))
    print(f"\n{sum(outcomes)}/{len(outcomes)} fix prompts produced a working fix")
    return 0 if outcomes and all(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
