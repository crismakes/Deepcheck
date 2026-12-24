<p align="right"><strong>English</strong> | <a href="README.zh-CN.md">简体中文</a></p>

# Deepcheck

**A software design checkup skill for AI coding agents — built for both developers and non-coders.**

Many projects (especially AI-generated / Vibe Coded ones) appear to "work and pass tests" while quietly rotting underneath: a tiny feature request requires editing five files, errors get silently swallowed, and fixing one bug creates two more.

Inspired by John Ousterhout's *A Philosophy of Software Design* (2nd Edition), **Deepcheck** turns those principles into an **evidence-first, anti-false-positive, read-only** design review workflow instead of dumping textbook summaries into a prompt:

- **For non-coders / Vibe Coders**: get a clear **10-point health score**, a **plain-language summary**, understandable risks, and a **copy-paste AI fix prompt** for every finding.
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

`install.sh` automatically detects existing agent skill directories (`~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`) and creates symlinks. You can also target a specific agent or copy files instead:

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
   - **Module / Repo Audit**: **10-point score** across 4 dimensions (2.5 pts each). Every deduction must map to a real finding in a **single primary dimension** (no double-deduction). Clean code scores `10.0 / 10.0`.
   - **Diff / PR Review**: **Net Complexity Delta** (`Net Reduced` / `Neutral` / `Slightly Increased` / `Significantly Amplified`) and **Merge Verdict** (`Ready to Merge` / `Minor Fixes Before Merge` / `Blocked`).
   - **Re-review**: Adds a resolution ledger (`Resolved` / `Unresolved` / `New Debt Introduced`).
2. **Findings**: Ordered by real impact, separating defects (`P1` / `P2` / `P3`) from evidenced `Design Debt`. Every item includes **plain-language impact**, `file:line` evidence, minimal fix, and a **copy-paste AI fix prompt**.
3. **Coverage, Preserved Designs & Open Questions**: Documents sampled flows, coverage gaps, **deliberately preserved valid designs** (e.g. compatibility shims or protocol adapters), and unverified items (never deducted).
4. **Verification Log**: Exact build/test commands run and confirmation that Git working tree state remained untouched.

### Example Snippet

> ## Overview & Verdict
> - **Mode & Scope**: Module audit (`imports/`, tracing CSV and JSON import entrypoints and tests)
> - **Plain-Language Summary**: Both importers work today, but customer ID parsing is duplicated across two entrypoints—changing the ID format later can easily update one and silently break the other.
> - **Score**: **9.5 / 10.0** (scoped to sampled paths; does not represent uncovered areas)
>
> | Dimension | Score | Deduction Basis |
> | --- | --- | --- |
> | Module Depth & Encapsulation | 2.5 / 2.5 | No deduction |
> | Dependencies & Change Amplification | 2.0 / 2.5 | Finding 1 (-0.5) |
> | Error Semantics | 2.5 / 2.5 | No deduction |
> | Contract Clarity & Consistency | 2.5 / 2.5 | No deduction |
>
> ## Findings
> 1. **[Design Debt] `imports/csv.py:42` — Both import entrypoints independently parse customer IDs as integers.**
>    - **Primary Dimension / Principles**: Dependencies & Change Amplification · Change Amplification, Information Leakage
>    - **Plain-Language Impact & Scenario**: The same "normalize customer ID" rule lives in both CSV and JSON importers. If leading zeroes become valid (e.g., `00123`), updating only CSV while missing `imports/json.py:31` causes the same customer to match different records.
>    - **Evidence & Verification**: `imports/csv.py:42` and `imports/json.py:31` duplicate integer conversion (source-derived).
>    - **Minimal Fix**: Extract a shared customer ID parser and add dual-entrypoint tests covering normal and leading-zero IDs.
>    - **AI Fix Prompt**: `Extract the duplicated customer ID parsing logic in imports/csv.py:42 and imports/json.py:31 into a single shared function while preserving existing behavior, add dual-entrypoint unit tests covering regular IDs and leading-zero IDs (such as 00123), and run the full test suite.`

---

## Built-In Anti-False-Positive Safeguards

Most LLM review prompts nitpick style, criticize thin compatibility layers, or invent deductions to avoid giving a perfect score. Deepcheck prevents this with four guardrails:

1. **Three-Column Red-Flag Reference**: [references/red-flags.md](skills/deepcheck/references/red-flags.md) maps 21 diagnostics 1:1 onto the 4 scoring dimensions, requiring a check against **"When This Design Is Reasonable"** before raising any finding.
2. **Three-Part Evidence Bar**: Every finding requires locatable code evidence, a concrete trigger/maintenance scenario, and an explainable consequence. Line count, parameter count, or naming taste alone never qualify.
3. **Single-Dimension, Evidence-Bound Scoring**: One finding deducts in one primary dimension only; open questions and coverage gaps never deduct; clean code legitimately scores `10.0 / 10.0`.
4. **Zero-Dependency Read-Only Scope Probe**: [scripts/scope_probe.py](skills/deepcheck/scripts/scope_probe.py) deterministically inspects default branch, `merge-base`, working tree status, and recent commit hotspots.

---

## Repository Layout

```text
Deepcheck/
├── README.md                         # English documentation
├── README.zh-CN.md                   # Simplified Chinese documentation
├── LICENSE                           # MIT License
├── install.sh                        # One-step installer for Codex / Claude Code / Antigravity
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
