#!/usr/bin/env python3
"""生成 Markdown 追踪矩阵：功能点 → 业务规则 → 用例。"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def collect_cases(path: Path) -> list[dict[str, Any]]:
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    cases: list[dict[str, Any]] = []
    for file in files:
        data = load_json(file)
        if isinstance(data, dict):
            cases.extend(data.get("cases", []))
    return cases


def escape(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 Markdown 追踪矩阵")
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    feature_data = load_json(args.features)
    features = feature_data.get("features", [])
    cases = collect_cases(args.cases)

    by_rule: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        trace = case.get("traceability", {})
        if not isinstance(trace, dict):
            continue
        for rule_id in trace.get("rule_ids", []):
            by_rule[str(rule_id)].append(case)

    lines = [
        "# 需求-规则-用例追踪矩阵",
        "",
        f"- Run ID: `{feature_data.get('run_id', '')}`",
        f"- 文档: {feature_data.get('document', {}).get('title', '')}",
        f"- 文档版本: {feature_data.get('document', {}).get('version', '')}",
        f"- 功能点: {len(features)} 个",
        f"- 用例: {len(cases)} 条",
        "",
        "## 覆盖总览",
        "",
        "| 功能点 | 规则数 | 可测试规则 | 已覆盖规则 | 覆盖率 |",
        "|---|---:|---:|---:|---:|",
    ]

    for feature in features:
        rules = feature.get("business_rules", [])
        testable = [rule for rule in rules if rule.get("testable")]
        covered = [rule for rule in testable if by_rule.get(str(rule.get("rule_id")))]
        rate = f"{len(covered) / len(testable) * 100:.0f}%" if testable else "N/A"
        lines.append(
            f"| {escape(feature.get('feature_id'))} {escape(feature.get('title'))} "
            f"| {len(rules)} | {len(testable)} | {len(covered)} | {rate} |"
        )

    lines.extend([
        "",
        "## 明细",
        "",
        "| 功能点 | 规则 ID | 规则描述 | 用例数 | 用例 | 状态 |",
        "|---|---|---|---:|---|---|",
    ])

    for feature in features:
        for rule in feature.get("business_rules", []):
            rule_id = str(rule.get("rule_id", ""))
            related = by_rule.get(rule_id, [])
            if related:
                status = "已覆盖"
            elif rule.get("testable"):
                status = "**未覆盖**"
            else:
                status = "不适用"
            case_text = "<br>".join(
                f"{escape(case.get('case_id'))} {escape(case.get('title'))}"
                for case in related
            )
            lines.append(
                f"| {escape(feature.get('feature_id'))} | `{escape(rule_id)}` "
                f"| {escape(rule.get('text'))} | {len(related)} | {case_text} | {status} |"
            )

    questions = feature_data.get("open_questions", [])
    if questions:
        lines.extend([
            "",
            "## 待确认问题",
            "",
            "| 问题 ID | 影响 | 问题 | 相关功能点 | 状态 |",
            "|---|---|---|---|---|",
        ])
        for question in questions:
            lines.append(
                f"| {escape(question.get('question_id'))} "
                f"| {escape(question.get('impact'))} "
                f"| {escape(question.get('question'))} "
                f"| {escape('、'.join(question.get('related_features', [])))} "
                f"| {escape(question.get('status'))} |"
            )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"已生成: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
