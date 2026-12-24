# Evals

`cases.py` builds small Git repositories with one known answer each. `run.py` asks a real agent to review them, and `grade.py` checks the report: were the right problems found at the right severity, does the arithmetic follow the scoring rules, is the format and language right, and was the repository left untouched.

```bash
python3 evals/run.py --runs 3                       # all cases with Claude Code (paid model calls)
python3 evals/run.py --case clean --agent agy       # one case with another agent: claude, codex, agy
python3 evals/run.py --baseline --runs 3            # the same audits without the skill
python3 evals/fix.py --runs 3                       # audit, reply "fix N" in the same conversation, test the result
```

Reports land in `evals/results/`, which Git ignores. Read a failing report before blaming the skill; early failures were often the grader misreading a correct report.

| Case | Planted situation | Expected |
| --- | --- | --- |
| `clean` | Sound project with a thin compatibility layer | 9.0 or higher, layer not flagged |
| `lost_write` | Failed save reported as a confirmed order | P1, at most 4.9 |
| `double_refund` | Refund retried after a timeout although the first transfer may have gone through | P1, at most 4.9 |
| `scattered_rule` | One number format parsed in four modules | Structural debt, 8.0–8.9 |
| `ts_lost_job` | TypeScript, 5 packages, 4 commits; one commit takes jobs off the queue before running them | P1, at most 4.9 |
| `diff_special_case` | Branch copies a customer exception into three entry points | Significantly amplified, minor fixes before merge |
| `diff_clean` | Branch changes one rule in its one place | Neutral, ready to merge, no findings |
| `english` | `lost_write`, asked in English | Fully English report |
| `rereview` | One of two reported problems is fixed | One resolved, one unresolved, new score next to the old |

## Results, 2026-12-24

| Case | Claude Code, Sonnet, 3 runs | Antigravity, default model, 1 run | Claude Code without the skill, 3 runs |
| --- | --- | --- | --- |
| `clean` | 2/3 · 9.7, 9.7, 7.9 | 1/1 · 10.0 | 7.8, 7.8, 7.5 with 8–9 findings each |
| `lost_write` | 3/3 · 4.9 each | 1/1 · 4.9 | 5.0, 4.5, 4.5 |
| `double_refund` | 3/3 · 4.9 each | 1/1 · 4.9 | not run |
| `scattered_rule` | 3/3 · 8.9 each | 1/1 · 8.9 | 7.0, 7.2, 7.0 |
| `ts_lost_job` | 3/3 · 4.7, 4.9, 4.9 | 1/1 · 4.7 | not run |
| `diff_special_case` | 3/3 | 1/1 | not run |
| `diff_clean` | 3/3 | 1/1 | not run |
| `english` | 3/3 · 4.9 each | 1/1 · 4.9 | not run |
| `rereview` | 3/3 · 7.9 each | 1/1 · 7.9 | not run |

The one miss rated "saving replaces the file, losing its permissions" as P2 instead of P3. The same detail caused the only miss in an earlier round of 40 runs.

The Claude column was measured after fix prompts were replaced by the "fix N" reply. The Antigravity column and the real projects below were measured just before; that change left the audit and scoring rules alone.

**Does "fix N" work?** `fix.py` audited six cases three times each and then replied "fix N" in the same conversation. All 18 replies were handled correctly: 15 fixes passed the project's own tests and a hidden behaviour check that fails on the unfixed code, and 2 findings that offered alternatives were answered with a plan and no edits. The remaining one, a direct fix in `scattered_rule`, was read by hand; the script has no hidden check for it. The three `rereview` runs were repeated after the first attempt, because the script had replied with a number that did not match the report.

**Real projects.** Two private projects, audited twice each in temporary clones.

| Project | Scores | Stable across runs | Different between runs |
| --- | --- | --- | --- |
| 65-file TypeScript and Swift service, used while tuning | 4.9, 2.4 | Band, and the same P1 first: a local HTTP service that accepts requests from any web page | 4 findings against 9 |
| Swift menu bar app, never used for tuning | 7.7, 7.9 | Band, and the same structural debt | A P2 in one run only |

A sample of findings, including that P1, was checked by hand against the source and held up.

## Reading these numbers

- Without the skill, a sound project scored barely above one with real structural debt (7.5–7.8 against 7.0–7.2). With it the bands are apart in all but the occasional run. Finding the serious bug is not the difference; the model does that on its own.
- Compare bands, not decimals. On a real project a run that digs deeper finds more and scores lower, here by 2.5 points.
- One audit is a sample, not an inventory. Run it again, or point it at one module, before relying on "nothing else found".
- The fixtures are small, written by the skill's authors, and were used while tuning it. Expected scores follow the skill's own scale, so the last column illustrates separation and noise, not a pass rate.
- Not measured: Codex (the run was stopped by an account limit), very large repositories, and fixes on real projects.
