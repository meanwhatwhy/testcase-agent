#!/usr/bin/env python3
"""校验测试用例包（02-cases/*.json）。

用法：
    python3 scripts/validate_cases.py examples/features.json examples/cases

`examples/cases` 可以是单个 JSON 文件，也可以是包含多个 JSON 的目录。
退出码 0 表示通过（允许 warning），1 表示存在 error。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

CASE_ID_RE = re.compile(r"^TC-[A-Z0-9-]+$")
CASE_TYPES = {
    "functional", "negative", "boundary", "permission", "state",
    "security", "performance", "compatibility", "data", "integration",
    "usability",
}
TECHNIQUES = {
    "equivalence_partitioning", "boundary_value", "decision_table",
    "state_transition", "pairwise", "error_guessing", "role_matrix",
    "concurrency", "contract", "scenario",
}
AUTOMATION = {"api", "ui", "unit", "performance", "security", "manual"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
REVIEW_STATUSES = {"pending", "approved", "revise", "rejected"}

REQUIRED_CASE_FIELDS = [
    "case_id", "feature_id", "title", "type", "priority", "technique",
    "automation", "preconditions", "test_data", "steps",
    "expected_result", "postconditions", "traceability", "tags", "review",
]
GENERIC_EXPECTED = {
    "正常", "正确", "成功", "符合预期", "功能正常", "无异常", "ok", "pass",
    "结果正确", "达到预期",
}
PLACEHOLDER_RE = re.compile(
    r"(合法|有效|正确|任意|某个|某某|xxx|XXX|待定|示例|举例|\.\.\.|…)"
)
SIGNATURE_NOISE_RE = re.compile(r"[\s，。,.、；;：:（）()\[\]【】\"'“”‘’_\-]+")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def ok(self) -> bool:
        return not self.errors

    def print(self) -> None:
        for message in self.errors:
            print(f"[ERROR] {message}")
        for message in self.warnings:
            print(f"[WARN]  {message}")
        print()
        print(f"结果: {len(self.errors)} error(s), {len(self.warnings)} warning(s)")
        if self.ok():
            print("校验通过。")
        else:
            print("校验失败，请修复 error 后重试。")


def load_json(path: Path, report: Report) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.error(f"文件不存在: {path}")
    except json.JSONDecodeError as exc:
        report.error(f"JSON 解析失败 {path}: {exc}")
    return None


def require_keys(obj: dict[str, Any], keys: list[str], where: str, report: Report) -> bool:
    missing = [key for key in keys if key not in obj]
    if missing:
        report.error(f"{where} 缺少字段: {', '.join(missing)}")
        return False
    return True


def normalize(text: str) -> str:
    return SIGNATURE_NOISE_RE.sub("", text).lower()


def expected_is_generic(text: str) -> bool:
    normalized = text.strip().lower().rstrip("。.!！")
    if normalized in GENERIC_EXPECTED:
        return True
    return any(phrase == normalized for phrase in GENERIC_EXPECTED) or len(normalized) < 4


def check_bundle(
    bundle: dict[str, Any],
    path: Path,
    features: dict[str, dict[str, Any]],
    seen_case_ids: set[str],
    seen_titles: dict[str, str],
    report: Report,
) -> None:
    where = f"用例包 {path.name}"
    if not require_keys(
        bundle, ["run_id", "feature_id", "cases", "coverage"], where, report
    ):
        return

    feature_id = str(bundle.get("feature_id", ""))
    feature = features.get(feature_id)
    if feature is None:
        report.error(f"{where} feature_id 不存在于功能点文件: {feature_id!r}")
        return

    rules = {
        str(rule.get("rule_id")): rule
        for rule in feature.get("business_rules", [])
        if isinstance(rule, dict)
    }
    sections = {
        str(ref.get("section"))
        for ref in feature.get("source_refs", [])
        if isinstance(ref, dict)
    }

    cases = bundle.get("cases")
    if not isinstance(cases, list):
        report.error(f"{where} cases 必须是数组")
        return
    if not cases:
        report.error(f"{where} cases 不能为空")
        return

    bundle_case_ids: list[str] = []
    covered_rules: set[str] = set()
    type_counts: Counter[str] = Counter()
    technique_counts: set[str] = set()
    data_signatures: dict[str, str] = {}

    for index, case in enumerate(cases, start=1):
        label = f"{where} cases[{index}]"
        if not isinstance(case, dict):
            report.error(f"{label} 不是对象")
            continue
        if not require_keys(case, REQUIRED_CASE_FIELDS, label, report):
            continue

        case_id = str(case.get("case_id", ""))
        label = f"用例 {case_id or index}"
        if not CASE_ID_RE.match(case_id):
            report.error(f"{label} case_id 格式非法: {case_id!r}")
        if case_id in seen_case_ids:
            report.error(f"{label} case_id 全局重复")
        seen_case_ids.add(case_id)
        bundle_case_ids.append(case_id)

        if str(case.get("feature_id", "")) != feature_id:
            report.error(f"{label} feature_id 与用例包不一致")
        if case.get("type") not in CASE_TYPES:
            report.error(f"{label} type 非法: {case.get('type')!r}")
        if case.get("priority") not in PRIORITIES:
            report.error(f"{label} priority 非法: {case.get('priority')!r}")
        if case.get("technique") not in TECHNIQUES:
            report.error(f"{label} technique 非法: {case.get('technique')!r}")
        if case.get("automation") not in AUTOMATION:
            report.error(f"{label} automation 非法: {case.get('automation')!r}")
        if case.get("type") in CASE_TYPES:
            type_counts[str(case.get("type"))] += 1
        if case.get("technique") in TECHNIQUES:
            technique_counts.add(str(case.get("technique")))

        title = str(case.get("title", "")).strip()
        if len(title) < 4:
            report.error(f"{label} title 过短")
        normalized_title = normalize(title)
        if normalized_title in seen_titles:
            report.error(
                f"{label} 标题与 {seen_titles[normalized_title]} 重复: {title!r}"
            )
        else:
            seen_titles[normalized_title] = case_id

        preconditions = case.get("preconditions")
        if not isinstance(preconditions, list) or not preconditions:
            report.warn(f"{label} preconditions 为空，可能无法独立复现")

        test_data = case.get("test_data")
        if not isinstance(test_data, list):
            report.error(f"{label} test_data 必须是数组")
            test_data = []
        for d_index, item in enumerate(test_data, start=1):
            if not isinstance(item, dict):
                report.error(f"{label} test_data[{d_index}] 不是对象")
                continue
            if not require_keys(
                item, ["field", "value"], f"{label} test_data[{d_index}]", report
            ):
                continue
            value = str(item.get("value", ""))
            if PLACEHOLDER_RE.search(value):
                report.warn(
                    f"{label} test_data[{d_index}] 疑似占位数据: {value!r}"
                )

        steps = case.get("steps")
        if not isinstance(steps, list) or not steps:
            report.error(f"{label} steps 不能为空")
            steps = []
        for s_index, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                report.error(f"{label} steps[{s_index}] 不是对象")
                continue
            if not require_keys(
                step, ["step", "action", "expected"], f"{label} steps[{s_index}]", report
            ):
                continue
            if step.get("step") != s_index:
                report.error(f"{label} steps 编号不连续: 期望 {s_index}，实际 {step.get('step')}")
            if len(str(step.get("action", "")).strip()) < 3:
                report.error(f"{label} steps[{s_index}] action 过短")
            if not str(step.get("expected", "")).strip():
                report.error(f"{label} steps[{s_index}] expected 不能为空")

        expected = str(case.get("expected_result", "")).strip()
        if expected_is_generic(expected):
            report.error(f"{label} expected_result 过于笼统: {expected!r}")

        traceability = case.get("traceability")
        if not isinstance(traceability, dict):
            report.error(f"{label} traceability 必须是对象")
        else:
            if not require_keys(
                traceability, ["rule_ids", "source_sections"],
                f"{label} traceability", report,
            ):
                traceability = {}
            rule_ids = traceability.get("rule_ids", [])
            if not isinstance(rule_ids, list) or not rule_ids:
                report.error(f"{label} traceability.rule_ids 不能为空")
                rule_ids = []
            for rule_id in rule_ids:
                if rule_id not in rules:
                    report.error(
                        f"{label} 追踪了功能点中不存在的规则: {rule_id!r}"
                    )
                else:
                    covered_rules.add(str(rule_id))
            source_sections = traceability.get("source_sections", [])
            if not isinstance(source_sections, list) or not source_sections:
                report.error(f"{label} traceability.source_sections 不能为空")
            else:
                for section in source_sections:
                    if sections and str(section) not in sections:
                        report.warn(
                            f"{label} 来源章节 {section!r} 未出现在功能点 source_refs 中"
                        )

        tags = case.get("tags")
        if not isinstance(tags, list):
            report.error(f"{label} tags 必须是数组")

        review = case.get("review")
        if not isinstance(review, dict):
            report.error(f"{label} review 必须是对象")
        else:
            if review.get("status") not in REVIEW_STATUSES:
                report.error(f"{label} review.status 非法")
            score = review.get("score")
            if score is not None and (
                not isinstance(score, (int, float)) or not 0 <= float(score) <= 100
            ):
                report.error(f"{label} review.score 必须是 0–100 或 null")

        signature = normalize(
            title + "|" + json.dumps(test_data, ensure_ascii=False, sort_keys=True)
        )
        if signature in data_signatures:
            report.warn(
                f"{label} 与 {data_signatures[signature]} 的标题+数据高度相似"
            )
        else:
            data_signatures[signature] = case_id

        for ambiguity in feature.get("ambiguities", []):
            if (
                isinstance(ambiguity, dict)
                and ambiguity.get("impact") == "high"
                and "blocked-by-open-question" not in tags
            ):
                report.warn(
                    f"{label} 所属功能点有高影响歧义，但用例未标记 blocked-by-open-question"
                )
                break

    # 覆盖率字段一致性
    coverage = bundle.get("coverage")
    if not isinstance(coverage, dict):
        report.error(f"{where} coverage 必须是对象")
    else:
        total = coverage.get("total_cases")
        if total != len(cases):
            report.error(
                f"{where} coverage.total_cases={total!r} 与实际用例数 {len(cases)} 不一致"
            )
        for field, actual in (
            ("positive_cases", type_counts["functional"]),
            ("negative_cases", type_counts["negative"]),
            ("boundary_cases", type_counts["boundary"]),
        ):
            value = coverage.get(field)
            if isinstance(value, int) and value > len(cases):
                report.error(f"{where} coverage.{field} 大于总用例数")
            if isinstance(value, int) and value != actual:
                report.warn(
                    f"{where} coverage.{field}={value}，按 type 统计为 {actual}，请确认口径"
                )
        declared_rules = coverage.get("rules_covered")
        if isinstance(declared_rules, list):
            if set(map(str, declared_rules)) != covered_rules:
                report.warn(
                    f"{where} coverage.rules_covered 与实际追踪规则不一致"
                )
        declared_techniques = coverage.get("techniques_used")
        if isinstance(declared_techniques, list):
            if set(map(str, declared_techniques)) != technique_counts:
                report.warn(
                    f"{where} coverage.techniques_used 与实际使用技术不一致"
                )

    # 可测试规则覆盖
    testable_rules = {
        rid for rid, rule in rules.items() if rule.get("testable") is True
    }
    missing_rules = sorted(testable_rules - covered_rules)
    if missing_rules:
        report.error(
            f"{where} 以下可测试规则未被任何用例覆盖: {', '.join(missing_rules)}"
        )
    if not testable_rules:
        report.warn(f"{where} 没有 testable=true 的业务规则，用例可能缺少依据")

    # P0 最低覆盖
    if feature.get("priority") == "P0":
        if type_counts["functional"] < 1:
            report.error(f"{where} P0 功能点缺少正向用例")
        if type_counts["negative"] < 1:
            report.error(f"{where} P0 功能点缺少负向用例")
        if (
            type_counts["boundary"] + type_counts["state"]
            + type_counts["permission"] + type_counts["security"]
        ) < 1:
            report.warn(
                f"{where} P0 功能点缺少边界/状态/权限/安全类用例，请确认是否适用"
            )


def collect_case_files(path: Path, report: Report) -> list[Path]:
    if path.is_dir():
        files = sorted(path.glob("*.json"))
        if not files:
            report.error(f"目录中没有 JSON 文件: {path}")
        return files
    if path.is_file():
        return [path]
    report.error(f"用例路径不存在: {path}")
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="校验测试用例包")
    parser.add_argument("features", type=Path, help="01-features.json")
    parser.add_argument("cases", type=Path, help="用例 JSON 文件或目录")
    parser.add_argument("--report", type=Path, default=None, help="可选：输出 JSON 校验报告")
    args = parser.parse_args()

    report = Report()
    feature_data = load_json(args.features, report)
    if not isinstance(feature_data, dict):
        report.print()
        return 1

    features = {
        str(feature.get("feature_id")): feature
        for feature in feature_data.get("features", [])
        if isinstance(feature, dict)
    }
    files = collect_case_files(args.cases, report)
    seen_case_ids: set[str] = set()
    seen_titles: dict[str, str] = {}
    bundles = 0
    total_cases = 0

    for path in files:
        bundle = load_json(path, report)
        if not isinstance(bundle, dict):
            continue
        before = len(seen_case_ids)
        check_bundle(bundle, path, features, seen_case_ids, seen_titles, report)
        bundles += 1
        total_cases += len(bundle.get("cases", [])) if isinstance(bundle.get("cases"), list) else 0
        if len(seen_case_ids) == before and bundle.get("cases"):
            report.warn(f"{path.name} 没有产生可校验的新用例")

    report.print()
    print(f"统计: 用例包 {bundles} 个，用例 {total_cases} 条，功能点 {len(features)} 个。")

    if args.report:
        payload = {
            "ok": report.ok(),
            "errors": report.errors,
            "warnings": report.warnings,
            "stats": {
                "bundles": bundles,
                "cases": total_cases,
                "features": len(features),
            },
        }
        args.report.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return 0 if report.ok() else 1


if __name__ == "__main__":
    sys.exit(main())
