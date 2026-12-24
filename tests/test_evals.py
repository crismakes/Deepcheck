"""Offline checks for the eval suite and for rules stated in more than one file."""
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

from cases import CASES  # noqa: E402
from grade import CAP, COST, DIMENSIONS, grade  # noqa: E402
import fix  # noqa: E402
import run  # noqa: E402


def report(level="P1", total="4.9", error="0.0", title="`shop/repository.py:16` — lost"):
    return f"""## 总览与结论
- **总评**：**{total} / 10.0** · 覆盖程度：充分
| 维度 | 得分 | 扣分依据 |
| --- | --- | --- |
| 模块深度与封装 | 2.5 / 2.5 | 无扣分 |
| 依赖与变更放大 | 2.5 / 2.5 | 无扣分 |
| 错误语义 | {error} / 2.5 | 发现 1 |
| 契约清晰与一致 | 2.5 / 2.5 | 无扣分 |
## 审查发现
### 1. [{level}] {title}
- **主维度／原则**：错误语义 · 契约一致
## 覆盖范围、保留设计与待确认
## 验证记录
**下一步**：回复“修 1”我就直接改。
"""


EXPECT = {"kind": "score", "score": (0.0, 4.9), "finding": ("P1", ["shop/repository.py"])}


class GradeTest(unittest.TestCase):
    def test_correct_report_passes(self):
        self.assertEqual(grade(report(), EXPECT), [])

    def test_missing_cap_is_caught(self):
        self.assertTrue(any("rules give 4.9" in p for p in grade(report(total="7.5"), EXPECT)))

    def test_wrong_dimension_score_is_caught(self):
        self.assertTrue(any("findings imply 0.0" in p for p in grade(report(error="1.5"), EXPECT)))

    def test_missing_finding_and_forbidden_level_are_caught(self):
        problems = grade(report(level="结构债", total="8.9", error="1.7"),
                         {**EXPECT, "score": (8.0, 8.9), "forbid": {"STRUCT"}})
        self.assertEqual(len(problems), 2, problems)

    def test_diff_review_must_not_score(self):
        self.assertTrue(any("must not give" in p for p in grade(
            report(), {"kind": "diff", "delta": "持平", "merge": "可合并"})))

    def test_verdict_is_found_whatever_is_bold(self):
        expect = {"kind": "diff", "delta": "持平", "merge": "可合并"}
        for line in ("**复杂性净变化**：持平 · **合并建议**：`可合并`", "**复杂性净变化：持平** · **合并建议：可合并**"):
            text = f"## 总览与结论\n{line}\n## 审查发现\n## 覆盖范围\n## 验证记录\n"
            self.assertEqual(grade(text, expect), [])
        self.assertEqual(len(grade(text.replace("持平", "轻微增加"), expect)), 1)

    def test_previous_score_is_not_taken_for_the_new_one(self):
        old = "- 上轮总评：**9.0 / 10.0**\n- **总评**：**4.9 / 10.0**"
        self.assertEqual(grade(report().replace("- **总评**：**4.9 / 10.0**", old), EXPECT), [])
        for arrow in ("→", "->"):
            line = f"- Score: previous **9.0 / 10.0** {arrow} **4.9 / 10.0**"
            self.assertEqual(grade(report().replace("- **总评**：**4.9 / 10.0**", line), EXPECT), [])

    def test_sound_file_flagged_by_short_name_is_caught(self):
        self.assertTrue(any("although it is sound" in p for p in grade(
            report(title="`repository.py:16` — lost"), {**EXPECT, "not_flagged": "shop/repository.py"})))

    def test_english_diff_verdict(self):
        text = ("## Overview & Verdict\n**Net Complexity Delta**: Neutral · **Merge Verdict**: Ready to Merge\n"
                "## Findings\n## Coverage\n## Verification Log\n")
        for delta, merge in (("持平", "可合并"), ("Neutral", "Ready to Merge")):
            self.assertEqual(grade(text, {"kind": "diff", "delta": delta, "merge": merge}, "en"), [])

    def test_ledger_of_a_re_review_is_not_a_finding(self):
        ledger = "- **上轮发现核销**：\n  1. [P2] `shop/api.py:15`：已解决\n## 审查发现"
        self.assertEqual(grade(report().replace("## 审查发现", ledger), EXPECT), [])

    def test_numbered_links_are_not_findings(self):
        linked = report().replace("错误语义 · 契约一致", "错误语义 · 契约一致\n  1. [shop/api.py](file:///x)：调用处")
        self.assertEqual(grade(linked, EXPECT), [])

    def test_report_must_offer_to_fix_here(self):
        self.assertTrue(any("offering to fix" in p for p in grade(report().split("**下一步**")[0], EXPECT)))
        carried = report().replace("契约一致\n", "契约一致\n- **可直接发给 AI 的修复口令**：`改`\n")
        self.assertTrue(any("another AI" in p for p in grade(carried, EXPECT)))

    def test_language_leak_is_caught(self):
        self.assertIn("Chinese text in an English report", grade(report(), EXPECT, "en"))


class FixTest(unittest.TestCase):
    def test_a_finding_with_alternatives_needs_a_plan_first(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp).resolve() / "project"
            run.build(CASES["scattered_rule"], repo)
            text = report().replace("契约一致\n", "契约一致\n- **方案对比**：A 或 B\n")
            self.assertEqual(fix.judge("scattered_rule", repo, text, 1), "")
            (repo / "new.py").write_text("x\n")
            self.assertIn("before the plan", fix.judge("scattered_rule", repo, text, 1))
            self.assertIn("not listed", fix.judge("scattered_rule", repo, text, 2))
            self.assertEqual(fix.suggested(text), 1)

    def test_hidden_checks_fail_on_unfixed_code(self):
        for name in ("lost_write", "double_refund", "diff_special_case", "rereview"):
            with self.subTest(name), tempfile.TemporaryDirectory() as temp:
                repo = Path(temp).resolve() / "project"
                run.build(CASES[name], repo)
                self.assertTrue(fix.verify(name, repo))


class ConsistencyTest(unittest.TestCase):
    def test_scoring_numbers_agree_everywhere(self):
        def text(name):
            return re.sub(r"\s", "", (ROOT / name).read_text(encoding="utf-8"))

        def check(where, content, fragment):
            self.assertTrue(fragment in content, f"{where} should state {fragment}")

        skill, english, chinese = text("skills/deepcheck/SKILL.md"), text("README.md"), text("README.zh-CN.md")
        names = {"P1": "P1", "P2": "P2", "STRUCT": "结构债", "P3": "局部债或P3", "LOCAL": "局部债或P3"}
        for level, value in COST.items():
            check("SKILL.md", skill, f"{names[level]}扣{value}")
            check("README.zh-CN.md", chinese, f"{names[level]}扣{value}")
            check("README.md", english, f"−{value}")
        for level, value in CAP.items():
            check("SKILL.md", skill, f"有{names[level]}封顶{value}")
            check("README.zh-CN.md", chinese, f"有{names[level]}最高{value}")
            check("README.md", english, f"at{value}")

    def test_reference_sections_match_dimensions(self):
        flags = (ROOT / "skills/deepcheck/references/red-flags.md").read_text(encoding="utf-8")
        sections = re.findall(r"^## (.+)$", flags, re.MULTILINE)
        self.assertEqual(sections[:4], [zh for zh, _ in DIMENSIONS])
        rows = re.findall(r"^\| [^|]*。[^|]*\|[^|]+\|[^|]+\|$", flags, re.MULTILINE)
        self.assertEqual(len(rows), 21, "both READMEs advertise 21 diagnostics")

    def test_fixtures_build(self):
        for name, case in CASES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as temp:
                repo = Path(temp) / "project"
                run.build(case, repo)
                self.assertEqual(run.git(repo, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
