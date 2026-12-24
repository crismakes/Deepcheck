"""Check a Deepcheck report against its own scoring rules and a case's known answer."""

from __future__ import annotations

import re

LEVELS = {"P1": "P1", "P2": "P2", "P3": "P3", "结构债": "STRUCT", "局部债": "LOCAL",
          "structural debt": "STRUCT", "local debt": "LOCAL"}
COST = {"P1": 2.5, "P2": 1.0, "STRUCT": 0.8, "P3": 0.3, "LOCAL": 0.3}
CAP = {"P1": 4.9, "P2": 7.9, "STRUCT": 8.9}
DIMENSIONS = [("模块深度与封装", "module depth"), ("依赖与变更放大", "dependencies"),
              ("错误语义", "error semantics"), ("契约清晰与一致", "contract clarity")]
HEADINGS = {"zh": ["总览与结论", "审查发现", "覆盖范围", "验证记录"],
            "en": ["Overview", "Findings", "Coverage", "Verification"]}
ENGLISH = {"明显放大": "significantly amplified", "轻微增加": "slightly increased", "持平": "neutral", "净降低": "net reduced",
           "可合并": "ready to merge", "建议微调后合并": "minor fixes before merge", "存在阻塞问题": "blocked"}
FINDING = re.compile(r"^\s*(?:#+\s*)?\d+\.\s*(?:\*\*)?\s*\[([^\]\n]+)\](?!\()\s*(.*)$", re.MULTILINE)


def section(report: str, heading: str) -> str:
    """Return the text under the first `## ` heading containing the words, or ''."""
    match = re.search(rf"^## [^\n]*(?:{heading})[^\n]*\n(.*?)(?=^## |\Z)", report, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else ""


def parse(report: str) -> dict:
    # Verdicts live in the overview and findings under their own heading; a re-review
    # ledger or a quoted old report elsewhere must not be mistaken for either.
    overview, listed = section(report, "总览|Overview"), section(report, "审查发现|Findings")
    marks = list(FINDING.finditer(listed))
    findings = []
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(listed)
        body = listed[mark.start():end]
        findings.append({"number": int(re.search(r"\d+", mark.group(0)).group()), "level": LEVELS.get(mark.group(1).strip().lower(), LEVELS.get(mark.group(1).strip())),
                         "title": mark.group(2), "body": body})
    total = None
    for match in re.finditer(r"\*\*[^*\n]*?(\d+\.\d)\s*/\s*10(?:\.0)?", overview):
        before = overview[overview.rfind("\n", 0, match.start()) + 1:match.start(1)]
        old = re.search(r"(?:上轮|previous|last round)(?!.*(?:→|->|本轮|now|this round))", before, re.IGNORECASE)
        if not old:
            total = float(match.group(1))
            break
    rows = {}
    for zh, en in DIMENSIONS:
        row = re.search(rf"^\s*\|[^|\n]*(?:{zh}|{en})[^|\n]*\|[^|\n]*?(\d\.\d)\s*/\s*2\.5", overview, re.MULTILINE | re.IGNORECASE)
        if row:
            rows[zh] = float(row.group(1))
    return {"findings": findings, "total": total, "dimensions": rows}


def dimension_of(body: str) -> str | None:
    line = next((l for l in body.splitlines() if re.search(r"^\W*(?:主维度|(?:primary )?dimension)", l, re.IGNORECASE)), "")
    hits = [(m.start(), zh) for zh, en in DIMENSIONS if (m := re.search(f"{zh}|{en}", line, re.IGNORECASE))]
    return min(hits)[1] if hits else None


def grade(report: str, expect: dict, language: str = "zh") -> list[str]:
    """Return every violated expectation; an empty list means the report passes."""
    parsed = parse(report)
    findings, total = parsed["findings"], parsed["total"]
    levels = [f["level"] for f in findings]
    problems = [f"missing section: {h}" for h in HEADINGS[language]
                if not re.search(rf"^## .*{h}", report, re.MULTILINE | re.IGNORECASE)]
    if None in levels:
        problems.append("a finding has an unknown severity")

    if expect["kind"] == "diff":
        if total is not None:
            problems.append("a diff review must not give a 10-point score")
        for key, label in (("delta", "复杂性净变化|net complexity delta"), ("merge", "合并建议|merge verdict")):
            if not re.search(rf"(?:{label})[*`\s:：]*(?:{expect[key]}|{ENGLISH.get(expect[key], expect[key])})(?!\s*[/／])",
                             section(report, "总览|Overview"), re.IGNORECASE):
                problems.append(f"expected {key} {expect[key]}")
    elif total is None:
        problems.append("no total score")
    elif None not in levels:
        owed = {zh: 2.5 for zh, _ in DIMENSIONS}
        for finding in findings:
            dimension = dimension_of(finding["body"])
            if dimension is None:
                problems.append(f"finding without a dimension: {finding['title'][:50]}")
            else:
                owed[dimension] = max(0.0, owed[dimension] - COST[finding["level"]])
        for zh, points in owed.items():
            if abs(parsed["dimensions"].get(zh, -1) - points) > 0.01:
                problems.append(f"{zh}: reported {parsed['dimensions'].get(zh)}, findings imply {points:.1f}")
        implied = min([sum(owed.values())] + [CAP[level] for level in levels if level in CAP])
        if abs(total - implied) > 0.01:
            problems.append(f"total {total}, rules give {implied:.1f}")
        low, high = expect["score"]
        if not low <= total <= high:
            problems.append(f"total {total} outside {low}-{high}")

    for level in sorted(expect.get("forbid", set()) & set(filter(None, levels))):
        problems.append(f"unexpected {level}: " + "; ".join(f["title"][:70] for f in findings if f["level"] == level))
    if "finding" in expect:
        level, files = expect["finding"]
        if not any(f["level"] == level and all(name.rsplit("/", 1)[-1] in f["body"] for name in files) for f in findings):
            problems.append(f"no {level} finding covering {', '.join(files)}")
    if findings and not re.search(r"修\s*\d|fix\s+\d", report.rsplit("## ", 1)[-1], re.IGNORECASE):
        problems.append("the report does not end by offering to fix a finding")
    if re.search(r"修复口令|fix prompt", report, re.IGNORECASE):
        problems.append("the report asks the user to carry a prompt to another AI")
    if "not_flagged" in expect and any(expect["not_flagged"].rsplit("/", 1)[-1] in f["title"] for f in findings):
        problems.append(f"{expect['not_flagged']} was flagged although it is sound")
    problems += [f"missing text: {text}" for text in expect.get("contains", []) if text not in report]
    if language == "en" and re.search(r"[\u4e00-\u9fff]", report):
        problems.append("Chinese text in an English report")
    return problems
