<p align="right"><strong>English</strong> | <a href="README.zh-CN.md">简体中文</a></p>

# Deepcheck

**A software design checkup skill for AI coding agents — built for both developers and non-coders.**

Many projects (especially AI-generated / Vibe Coded ones) appear to "work and pass tests" while quietly rotting underneath: a tiny feature request requires editing five files, errors get silently swallowed, and fixing one bug creates two more.

Inspired by John Ousterhout's *A Philosophy of Software Design* (2nd Edition), **Deepcheck** turns those principles into an **evidence-first, anti-false-positive, read-only** design review workflow instead of dumping textbook summaries into a prompt:

- **For non-coders / Vibe Coders**: get a clear **10-point health score**, a **plain-language summary**, and understandable risks. Then reply **"fix 1"** and the same agent fixes it.
- **For developers / architects**: get exact `file:line` evidence, call-chain counter-evidence, explicit `source-derived` vs `verified-by-run` tagging, minimal fixes, and two-option trade-off comparisons for high-impact structural debt.

---

## Installation

Works with **Codex**, **Claude Code**, **Antigravity**, and any agent supporting `SKILL.md`.

### Option 1: Install via `skills` CLI

```bash
npx skills add crismakes/Deepcheck
```

### Option 2: Clone and run the installer

```bash
git clone https://github.com/crismakes/Deepcheck.git
cd Deepcheck
./install.sh
```

`install.sh` detects which agents you use (`~/.agents` or `~/.codex`, `~/.claude`, `~/.gemini/config`) and creates symlinks. It never replaces a `deepcheck` directory that differs from this version unless you pass `--force`. You can also target a specific agent or copy files instead:

```bash
./install.sh --target codex        # ~/.agents/skills/deepcheck
./install.sh --target claude       # ~/.claude/skills/deepcheck
./install.sh --target antigravity  # ~/.gemini/config/skills/deepcheck
./install.sh --copy                # copy files instead of symlinking
```

---

## Usage (Copy & Paste)

Deepcheck automatically infers the review mode from your repository state (feature branch / uncommitted changes → Diff review; path given → Module audit; clean default branch → Repo hotspot audit; prior report attached → Re-review).

### If you don't read code (Vibe Coding)

- **Full project health checkup**:
  > Use deepcheck to run a read-only design checkup on this project. Do not modify any files.
- **Check what AI just changed**:
  > Use deepcheck to review my recent changes and flag any hidden risks.
- **Verify fixes after addressing a report**:
  > Use deepcheck to re-review against the previous report and verify every finding is resolved.

- **Fix what the report found**, in the same conversation:
  > Fix 1

  "Fix 1 and 3" and "fix all" work too. The agent adds a test that reproduces the problem, fixes only what you picked, and runs the tests. For larger restructuring it shows you a plan first.

Reports are written in the language you ask in.

### If you are a developer

- **Review current branch / PR diff**:
  > Use deepcheck to review the current branch against `main`.
- **Audit a specific module**:
  > Use deepcheck to audit `src/billing`, focusing on cross-module coupling and error semantics.
- **Review an explicit commit range**:
  > Use deepcheck to review design changes across `v1.2.0...HEAD`.

---

## Report Format

Every review follows a fixed 4-section structure for consistent scanning and comparison:

1. **Overview & Verdict**: Mode, scope, a **one-sentence plain-language summary**, plus:
   - **Module / Repo Audit**: **10-point score** across 4 dimensions (2.5 pts each) with fixed deductions, a cap set by the worst finding, and a coverage level (see below).
   - **Diff / PR Review**: **Net Complexity Delta** (`Net Reduced` / `Neutral` / `Slightly Increased` / `Significantly Amplified`) and **Merge Verdict** (`Ready to Merge` / `Minor Fixes Before Merge` / `Blocked`).
   - **Re-review**: Adds a resolution ledger (`Resolved` / `Unresolved` / `New Debt Introduced`).
2. **Findings**: Ordered by real impact, separating defects (`P1` / `P2` / `P3`) from evidenced `Structural Debt` and `Local Debt`. Every item includes **plain-language impact**, `file:line` evidence, and a minimal fix. The report ends by telling you which one to fix first.
3. **Coverage, Preserved Designs & Open Questions**: Documents sampled flows, coverage gaps, **deliberately preserved valid designs** (e.g. compatibility shims or protocol adapters), and unverified items (never deducted).
4. **Verification Log**: Exact build/test commands run and confirmation that Git working tree state remained untouched.

### How to Read the Score

| Score | Meaning |
| --- | --- |
| 9.0–10.0 | Healthy; keep building |
| 8.0–8.9 | Design debt; address it when you next touch that area |
| 5.0–7.9 | A clear defect or several debts; schedule a fix |
| 0.0–4.9 | Serious risk; fix the worst finding before adding features |

- **Fixed deductions**: P1 −2.5, P2 −1.0, structural debt −0.8, local debt / P3 −0.3. No findings means no deductions.
- **The worst finding caps the total**: P1 at 4.9, P2 at 7.9, structural debt at 8.9. Perfect marks elsewhere cannot hide a data-loss bug.
- **Coverage is stated next to the score**: `Full`, `Partial` (score marked provisional), or `Insufficient` (no score). A shallow look cannot pass as a clean bill of health.

### Example Snippet

> ## Overview & Verdict
> - **Mode & Scope**: Module audit (`imports/`, tracing CSV and JSON import entrypoints and tests)
> - **Plain-Language Summary**: Both importers work today, but customer ID parsing is duplicated across two entrypoints—changing the ID format later can easily update one and silently break the other.
> - **Score**: **9.7 / 10.0** · Healthy; keep building · Coverage: Full (sampled scope only)
>
> | Dimension | Score | Deduction Basis |
> | --- | --- | --- |
> | Module Depth & Encapsulation | 2.5 / 2.5 | No deduction |
> | Dependencies & Change Amplification | 2.2 / 2.5 | Finding 1 (−0.3) |
> | Error Semantics | 2.5 / 2.5 | No deduction |
> | Contract Clarity & Consistency | 2.5 / 2.5 | No deduction |
>
> Subtotal 9.7
>
> ## Findings
>
> ### 1. [Local Debt] `imports/csv.py:42` — Both import entrypoints independently parse customer IDs as integers
> - **Primary Dimension / Principles**: Dependencies & Change Amplification · Change Amplification, Information Leakage
> - **Plain-Language Impact & Scenario**: The same "normalize customer ID" rule lives in both CSV and JSON importers. If leading zeroes become valid (e.g., `00123`), updating only CSV while missing `imports/json.py:31` causes the same customer to match different records.
> - **Evidence & Verification**: `imports/csv.py:42` and `imports/json.py:31` duplicate integer conversion (source-derived).
> - **Minimal Fix**: Extract a shared customer ID parser and add dual-entrypoint tests covering normal and leading-zero IDs.
>
> **Next Step**: reply "fix 1" and I will change it.

---

## Built-In Anti-False-Positive Safeguards

Most LLM review prompts nitpick style, criticize thin compatibility layers, or invent deductions to avoid giving a perfect score. Deepcheck prevents this with four guardrails:

1. **Three-Column Red-Flag Reference**: [references/red-flags.md](skills/deepcheck/references/red-flags.md) maps 21 diagnostics 1:1 onto the 4 scoring dimensions, requiring a check against **"When This Design Is Reasonable"** before raising any finding.
2. **Three-Part Evidence Bar**: Every finding requires locatable code evidence, a concrete trigger/maintenance scenario, and an explainable consequence. Line count, parameter count, or naming taste alone never qualify.
3. **Single-Dimension, Evidence-Bound Scoring**: One finding deducts once, in one primary dimension; open questions and coverage gaps never deduct; clean code legitimately scores `10.0 / 10.0`.
4. **Zero-Dependency Read-Only Scope Probe**: [scripts/scope_probe.py](skills/deepcheck/scripts/scope_probe.py) deterministically inspects default branch, `merge-base`, working tree status, and recent commit hotspots. It handles stale local branches and stops with an error on a bad path or baseline instead of guessing.

The [evals](evals/README.md) run the skill against fixture repositories with known answers. In the latest round a sound project scored 9.7 with Deepcheck in two of three runs (7.9 once), against 7.5–7.8 when the same model reviewed it without. All 18 "fix N" replies were handled correctly. On larger projects a single audit samples the core flows and will miss some problems; the write-up covers this and what has not been measured.

---

## Repository Layout

```text
Deepcheck/
├── README.md                         # English documentation
├── README.zh-CN.md                   # Simplified Chinese documentation
├── LICENSE                           # MIT License
├── install.sh                        # One-step installer for Codex / Claude Code / Antigravity
├── tests/                            # Offline tests for the probe, installer, and eval grader
├── evals/                            # Fixture repos with known answers, run against real agents
└── skills/
    └── deepcheck/
        ├── SKILL.md                  # Core workflow, mode inference, 10-pt rubric & 4-section template
        ├── references/
        │   └── red-flags.md          # 21 three-column diagnostics aligned 1:1 with the 4 dimensions
        └── scripts/
            └── scope_probe.py        # Zero-dependency read-only git baseline & hotspot probe
```

## Attribution & License

All review workflows, diagnostic tables, and examples are original work inspired by John Ousterhout's *A Philosophy of Software Design* (2nd Edition).

Licensed under the [MIT License](LICENSE).
