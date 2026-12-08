#!/usr/bin/env python3
"""把功能点 JSON 与用例 JSON 导出为测试团队可直接使用的 Excel。

依赖 openpyxl：
    python3 -m pip install openpyxl
DSH 内置 Python 已自带 openpyxl，可直接使用其解释器运行。

用法：
    python3 scripts/export_to_xlsx.py \
        --features examples/features.json \
        --cases examples/cases \
        --output examples/testcases.xlsx
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError as exc:  # pragma: no cover - 仅用于友好提示
    raise SystemExit(
        "缺少 openpyxl。请运行 `python3 -m pip install openpyxl`，"
        "或使用 DSH 内置 Python 解释器。"
    ) from exc

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
TITLE_FONT = Font(bold=True, size=14)
THIN = Side(style="thin", color="D9E2F3")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
PRIORITY_FILLS = {
    "P0": PatternFill("solid", fgColor="FCE4E4"),
    "P1": PatternFill("solid", fgColor="FFF2CC"),
    "P2": PatternFill("solid", fgColor="E2EFDA"),
    "P3": PatternFill("solid", fgColor="F2F2F2"),
}
STATUS_FILLS = {
    "approved": PatternFill("solid", fgColor="E2EFDA"),
    "pending": PatternFill("solid", fgColor="FFF2CC"),
    "revise": PatternFill("solid", fgColor="FCE4E4"),
    "rejected": PatternFill("solid", fgColor="F8CBAD"),
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def collect_cases(path: Path) -> list[dict[str, Any]]:
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    bundles = []
    for file in files:
        data = load_json(file)
        if isinstance(data, dict) and isinstance(data.get("cases"), list):
            bundles.append(data)
    return bundles


def style_header(ws, row: int = 1) -> None:
    for cell in ws[row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def set_widths(ws, widths: dict[int, int]) -> None:
    for index, width in widths.items():
        ws.column_dimensions[get_column_letter(index)].width = width


def write_rows(ws, rows: list[list[Any]], widths: dict[int, int]) -> None:
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
            cell.border = BORDER
    set_widths(ws, widths)
    style_header(ws)


def build_summary(
    wb: Workbook,
    feature_data: dict[str, Any],
    bundles: list[dict[str, Any]],
    cases: list[dict[str, Any]],
) -> None:
    ws = wb.active
    ws.title = "概览"
    document = feature_data.get("document", {})
    features = feature_data.get("features", [])
    type_counts = Counter(str(case.get("type")) for case in cases)
    priority_counts = Counter(str(case.get("priority")) for case in cases)
    status_counts = Counter(
        str(case.get("review", {}).get("status", "pending"))
        for case in cases
        if isinstance(case.get("review"), dict)
    )
    rows = [
        ["文档标题", document.get("title", "")],
        ["文档版本", document.get("version", "")],
        ["文档哈希", document.get("doc_hash", "")],
        ["Run ID", feature_data.get("run_id", "")],
        ["功能点数量", len(features)],
        ["用例数量", len(cases)],
        ["待确认问题数量", len(feature_data.get("open_questions", []))],
        ["P0 用例", priority_counts.get("P0", 0)],
        ["P1 用例", priority_counts.get("P1", 0)],
        ["P2 用例", priority_counts.get("P2", 0)],
        ["P3 用例", priority_counts.get("P3", 0)],
        ["正向用例", type_counts.get("functional", 0)],
        ["负向用例", type_counts.get("negative", 0)],
        ["边界用例", type_counts.get("boundary", 0)],
        ["已批准用例", status_counts.get("approved", 0)],
        ["待评审用例", status_counts.get("pending", 0)],
        ["需修改用例", status_counts.get("revise", 0)],
    ]
    ws["A1"] = "测试用例生成结果概览"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:B1")
    ws.append([])
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, min_col=1, max_col=2):
        row[0].font = Font(bold=True)
        row[0].fill = PatternFill("solid", fgColor="DDEBF7")
        for cell in row:
            cell.border = BORDER
            cell.alignment = WRAP
    set_widths(ws, {1: 22, 2: 80})


def build_features(wb: Workbook, feature_data: dict[str, Any]) -> None:
    ws = wb.create_sheet("功能点")
    rows = []
    for feature in feature_data.get("features", []):
        rules = feature.get("business_rules", [])
        rows.append([
            feature.get("feature_id", ""),
            " > ".join(feature.get("module_path", [])),
            feature.get("title", ""),
            feature.get("category", ""),
            feature.get("change_type", ""),
            feature.get("priority", ""),
            feature.get("risk", ""),
            feature.get("description", ""),
            "、".join(feature.get("actor", [])),
            len(rules),
            len(feature.get("ambiguities", [])),
            "；".join(
                f"{ref.get('section', '')}: {ref.get('quote', '')[:60]}"
                for ref in feature.get("source_refs", [])
                if isinstance(ref, dict)
            ),
            feature.get("status", ""),
            feature.get("confidence", ""),
        ])
    headers = [
        "功能点ID", "模块路径", "标题", "分类", "变更类型", "优先级", "风险",
        "描述", "角色", "规则数", "歧义数", "来源", "状态", "置信度",
    ]
    ws.append(headers)
    write_rows(ws, rows, {
        1: 18, 2: 28, 3: 30, 4: 13, 5: 10, 6: 8, 7: 8,
        8: 48, 9: 16, 10: 8, 11: 8, 12: 48, 13: 11, 14: 9,
    })
    for row in ws.iter_rows(min_row=2):
        priority = row[5].value
        if priority in PRIORITY_FILLS:
            for cell in row:
                cell.fill = PRIORITY_FILLS[priority]


def build_cases(wb: Workbook, cases: list[dict[str, Any]], feature_titles: dict[str, str]) -> None:
    ws = wb.create_sheet("测试用例")
    rows = []
    for case in cases:
        steps = case.get("steps", [])
        step_text = "\n".join(
            f"{step.get('step')}. {step.get('action')} → {step.get('expected')}"
            for step in steps
            if isinstance(step, dict)
        )
        data_text = "；".join(
            f"{item.get('field')}={item.get('value')}"
            for item in case.get("test_data", [])
            if isinstance(item, dict)
        )
        trace = case.get("traceability", {})
        review = case.get("review", {})
        rows.append([
            case.get("case_id", ""),
            case.get("feature_id", ""),
            feature_titles.get(case.get("feature_id", ""), ""),
            case.get("title", ""),
            case.get("type", ""),
            case.get("priority", ""),
            case.get("technique", ""),
            case.get("automation", ""),
            "\n".join(case.get("preconditions", [])),
            data_text,
            step_text,
            case.get("expected_result", ""),
            "\n".join(case.get("postconditions", [])),
            "、".join(trace.get("rule_ids", [])) if isinstance(trace, dict) else "",
            "、".join(trace.get("source_sections", [])) if isinstance(trace, dict) else "",
            review.get("status", "") if isinstance(review, dict) else "",
            review.get("score", "") if isinstance(review, dict) else "",
            "、".join(case.get("tags", [])),
        ])
    headers = [
        "用例ID", "功能点ID", "功能点", "用例标题", "类型", "优先级", "测试技术",
        "自动化", "前置条件", "测试数据", "步骤（操作 → 预期）", "预期结果",
        "后置条件", "追踪规则", "来源章节", "评审状态", "评分", "标签",
    ]
    ws.append(headers)
    write_rows(ws, rows, {
        1: 24, 2: 18, 3: 24, 4: 40, 5: 12, 6: 8, 7: 20, 8: 10,
        9: 28, 10: 32, 11: 60, 12: 36, 13: 22, 14: 28, 15: 14,
        16: 11, 17: 8, 18: 24,
    })
    for row in ws.iter_rows(min_row=2):
        priority = row[5].value
        if priority in PRIORITY_FILLS:
            row[5].fill = PRIORITY_FILLS[priority]
        status = row[15].value
        if status in STATUS_FILLS:
            row[15].fill = STATUS_FILLS[status]


def build_traceability(
    wb: Workbook,
    feature_data: dict[str, Any],
    cases: list[dict[str, Any]],
) -> None:
    ws = wb.create_sheet("追踪矩阵")
    by_rule: dict[str, list[str]] = {}
    for case in cases:
        trace = case.get("traceability", {})
        if not isinstance(trace, dict):
            continue
        for rule_id in trace.get("rule_ids", []):
            by_rule.setdefault(str(rule_id), []).append(str(case.get("case_id", "")))

    rows = []
    for feature in feature_data.get("features", []):
        for rule in feature.get("business_rules", []):
            rid = str(rule.get("rule_id", ""))
            case_ids = by_rule.get(rid, [])
            rows.append([
                feature.get("feature_id", ""),
                feature.get("title", ""),
                rid,
                rule.get("text", ""),
                "是" if rule.get("testable") else "否",
                len(case_ids),
                "、".join(case_ids),
                "已覆盖" if case_ids else ("不适用" if not rule.get("testable") else "未覆盖"),
            ])
    headers = [
        "功能点ID", "功能点", "规则ID", "规则描述", "可测试",
        "覆盖用例数", "覆盖用例", "覆盖状态",
    ]
    ws.append(headers)
    write_rows(ws, rows, {
        1: 18, 2: 28, 3: 30, 4: 60, 5: 8, 6: 10, 7: 42, 8: 10,
    })
    for row in ws.iter_rows(min_row=2):
        if row[7].value == "未覆盖":
            for cell in row:
                cell.fill = PatternFill("solid", fgColor="FCE4E4")


def build_questions(wb: Workbook, feature_data: dict[str, Any]) -> None:
    ws = wb.create_sheet("待确认问题")
    rows = []
    for question in feature_data.get("open_questions", []):
        source = question.get("source", {})
        rows.append([
            question.get("question_id", ""),
            question.get("question", ""),
            question.get("impact", ""),
            "、".join(question.get("related_features", [])),
            f"{source.get('section', '')}: {source.get('quote', '')}" if isinstance(source, dict) else "",
            question.get("status", ""),
            question.get("assumption") if question.get("assumption") is not None else "",
        ])
    headers = ["问题ID", "问题", "影响", "相关功能点", "来源", "状态", "当前假设"]
    ws.append(headers)
    write_rows(ws, rows, {
        1: 10, 2: 60, 3: 8, 4: 26, 5: 48, 6: 10, 7: 30,
    })


def main() -> int:
    parser = argparse.ArgumentParser(description="导出测试用例 Excel")
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    feature_data = load_json(args.features)
    bundles = collect_cases(args.cases)
    cases = [case for bundle in bundles for case in bundle.get("cases", [])]
    feature_titles = {
        str(feature.get("feature_id", "")): str(feature.get("title", ""))
        for feature in feature_data.get("features", [])
    }

    wb = Workbook()
    build_summary(wb, feature_data, bundles, cases)
    build_features(wb, feature_data)
    build_cases(wb, cases, feature_titles)
    build_traceability(wb, feature_data, cases)
    build_questions(wb, feature_data)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.output)
    print(f"已导出: {args.output}")
    print(f"功能点 {len(feature_data.get('features', []))} 个，用例 {len(cases)} 条，用例包 {len(bundles)} 个。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
