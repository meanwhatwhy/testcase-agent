#!/usr/bin/env python3
"""校验功能点中间表示（01-features.json）。

只依赖 Python 标准库，便于在 CI 或本地直接运行：
    python3 scripts/validate_features.py examples/features.json examples/source.md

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

FEATURE_ID_RE = re.compile(r"^F-[A-Z0-9-]+$")
RULE_ID_RE = re.compile(r"^BR-[A-Z0-9-]+$")
QUESTION_ID_RE = re.compile(r"^Q-[0-9]+$")

CATEGORIES = {
    "business", "ui", "api", "data", "permission",
    "integration", "config", "migration", "non_functional",
}
CHANGE_TYPES = {"new", "modified", "removed"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
RISKS = {"high", "medium", "low"}
IMPACTS = {"high", "medium", "low"}
FEATURE_STATUSES = {"draft", "confirmed", "needs_info"}
QUESTION_STATUSES = {"open", "answered", "closed"}
INPUT_TYPES = {
    "string", "integer", "decimal", "boolean", "date",
    "datetime", "enum", "file", "object", "array",
}

REQUIRED_FEATURE_FIELDS = [
    "feature_id", "title", "module_path", "category", "change_type",
    "priority", "risk", "description", "actor", "preconditions",
    "business_rules", "inputs", "outputs", "dependencies",
    "source_refs", "ambiguities", "confidence", "status",
]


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


def normalize(text: str) -> str:
    """归一化文本，用于原文引用定位。"""
    text = text.replace("\u3000", " ")
    text = re.sub(r"[*_`>#]", "", text)
    text = text.replace("|", "")
    text = re.sub(r"\s+", "", text)
    return text.strip()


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


def check_source_refs(refs: Any, doc_norm: str, where: str, report: Report) -> int:
    if not isinstance(refs, list) or not refs:
        report.error(f"{where} 的 source_refs 不能为空")
        return 0
    count = 0
    for index, ref in enumerate(refs, start=1):
        if not isinstance(ref, dict):
            report.error(f"{where} source_refs[{index}] 不是对象")
            continue
        section = str(ref.get("section", "")).strip()
        quote = str(ref.get("quote", "")).strip()
        if not section:
            report.error(f"{where} source_refs[{index}] 缺少 section")
        if len(quote) < 4:
            report.error(f"{where} source_refs[{index}] quote 过短，无法定位: {quote!r}")
            continue
        if normalize(quote) not in doc_norm:
            report.error(f"{where} source_refs[{index}] 原文引用无法定位: {quote[:60]!r}")
        count += 1
    return count


def check_feature(
    feature: dict[str, Any],
    index: int,
    feature_ids: set[str],
    doc_norm: str,
    report: Report,
) -> str | None:
    where = f"features[{index}]"
    if not isinstance(feature, dict):
        report.error(f"{where} 不是对象")
        return None
    if not require_keys(feature, REQUIRED_FEATURE_FIELDS, where, report):
        return None

    fid = str(feature.get("feature_id", ""))
    where = f"功能点 {fid or index}"
    if not FEATURE_ID_RE.match(fid):
        report.error(f"{where} feature_id 格式非法: {fid!r}")
    if fid not in feature_ids:
        report.error(f"{where} feature_id 重复或未登记: {fid!r}")

    title = str(feature.get("title", "")).strip()
    if len(title) < 2:
        report.error(f"{where} title 过短")

    module_path = feature.get("module_path")
    if not isinstance(module_path, list) or len(module_path) < 2:
        report.error(f"{where} module_path 至少需要两级")
    elif any(not str(part).strip() for part in module_path):
        report.error(f"{where} module_path 存在空层级")

    if feature.get("category") not in CATEGORIES:
        report.error(f"{where} category 非法: {feature.get('category')!r}")
    if feature.get("change_type") not in CHANGE_TYPES:
        report.error(f"{where} change_type 非法: {feature.get('change_type')!r}")
    if feature.get("priority") not in PRIORITIES:
        report.error(f"{where} priority 非法: {feature.get('priority')!r}")
    if feature.get("risk") not in RISKS:
        report.error(f"{where} risk 非法: {feature.get('risk')!r}")
    if feature.get("status") not in FEATURE_STATUSES:
        report.error(f"{where} status 非法: {feature.get('status')!r}")

    confidence = feature.get("confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
        report.error(f"{where} confidence 必须是 0–1 的数字")

    actor = feature.get("actor")
    if not isinstance(actor, list) or not actor:
        report.error(f"{where} actor 不能为空")

    rules = feature.get("business_rules")
    if not isinstance(rules, list):
        report.error(f"{where} business_rules 必须是数组")
        rules = []
    rule_ids: set[str] = set()
    for r_index, rule in enumerate(rules, start=1):
        if not isinstance(rule, dict):
            report.error(f"{where} business_rules[{r_index}] 不是对象")
            continue
        if not require_keys(
            rule, ["rule_id", "text", "source", "testable"],
            f"{where} business_rules[{r_index}]", report,
        ):
            continue
        rid = str(rule.get("rule_id", ""))
        if not RULE_ID_RE.match(rid):
            report.error(f"{where} rule_id 格式非法: {rid!r}")
        if rid in rule_ids:
            report.error(f"{where} rule_id 重复: {rid!r}")
        rule_ids.add(rid)
        if len(str(rule.get("text", "")).strip()) < 4:
            report.error(f"{where} 规则 {rid} 文本过短")
        check_source_refs([rule.get("source")], doc_norm, f"{where} 规则 {rid}", report)

    inputs = feature.get("inputs")
    if not isinstance(inputs, list):
        report.error(f"{where} inputs 必须是数组")
    else:
        for i_index, item in enumerate(inputs, start=1):
            if not isinstance(item, dict):
                report.error(f"{where} inputs[{i_index}] 不是对象")
                continue
            if not require_keys(
                item, ["name", "type", "required", "constraints"],
                f"{where} inputs[{i_index}]", report,
            ):
                continue
            if item.get("type") not in INPUT_TYPES:
                report.error(f"{where} inputs[{i_index}] type 非法: {item.get('type')!r}")
            if not isinstance(item.get("required"), bool):
                report.error(f"{where} inputs[{i_index}] required 必须是布尔值")

    check_source_refs(feature.get("source_refs"), doc_norm, where, report)

    ambiguities = feature.get("ambiguities")
    if not isinstance(ambiguities, list):
        report.error(f"{where} ambiguities 必须是数组")
        ambiguities = []
    high_ambiguity = False
    for a_index, ambiguity in enumerate(ambiguities, start=1):
        if not isinstance(ambiguity, dict):
            report.error(f"{where} ambiguities[{a_index}] 不是对象")
            continue
        if not require_keys(
            ambiguity, ["question", "impact", "source"],
            f"{where} ambiguities[{a_index}]", report,
        ):
            continue
        if ambiguity.get("impact") not in IMPACTS:
            report.error(f"{where} ambiguities[{a_index}] impact 非法")
        if ambiguity.get("impact") == "high":
            high_ambiguity = True
        check_source_refs(
            [ambiguity.get("source")], doc_norm,
            f"{where} ambiguities[{a_index}]", report,
        )

    dependencies = feature.get("dependencies")
    if not isinstance(dependencies, list):
        report.error(f"{where} dependencies 必须是数组")
    else:
        for dep in dependencies:
            if dep not in feature_ids:
                report.error(f"{where} 依赖不存在的功能点: {dep!r}")

    if high_ambiguity and feature.get("status") == "confirmed":
        report.warn(f"{where} 存在高影响歧义，但 status 已是 confirmed，请确认是否已答复")

    return fid


def main() -> int:
    parser = argparse.ArgumentParser(description="校验功能点中间表示")
    parser.add_argument("features", type=Path, help="01-features.json")
    parser.add_argument("source", type=Path, help="规范化后的源文档（Markdown/Text）")
    parser.add_argument("--report", type=Path, default=None, help="可选：输出 JSON 校验报告")
    args = parser.parse_args()

    report = Report()
    data = load_json(args.features, report)
    if data is None:
        report.print()
        return 1

    try:
        source_text = args.source.read_text(encoding="utf-8")
    except FileNotFoundError:
        report.error(f"源文档不存在: {args.source}")
        report.print()
        return 1
    doc_norm = normalize(source_text)

    if not isinstance(data, dict):
        report.error("根节点必须是对象")
        report.print()
        return 1
    if not require_keys(
        data, ["run_id", "document", "features", "open_questions"],
        "根节点", report,
    ):
        report.print()
        return 1

    document = data.get("document")
    if not isinstance(document, dict):
        report.error("document 必须是对象")
    else:
        require_keys(
            document, ["title", "source", "doc_hash", "version", "parsed_at"],
            "document", report,
        )

    features = data.get("features")
    if not isinstance(features, list) or not features:
        report.error("features 必须是非空数组")
        features = []

    feature_ids = [
        str(feature.get("feature_id", ""))
        for feature in features
        if isinstance(feature, dict)
    ]
    duplicates = [fid for fid, count in Counter(feature_ids).items() if count > 1]
    for fid in duplicates:
        report.error(f"feature_id 重复: {fid!r}")
    feature_id_set = set(feature_ids)

    checked: list[str] = []
    for index, feature in enumerate(features):
        fid = check_feature(feature, index, feature_id_set, doc_norm, report)
        if fid:
            checked.append(fid)

    questions = data.get("open_questions")
    if not isinstance(questions, list):
        report.error("open_questions 必须是数组")
        questions = []
    question_ids: set[str] = set()
    related_features: set[str] = set()
    for q_index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            report.error(f"open_questions[{q_index}] 不是对象")
            continue
        if not require_keys(
            question,
            ["question_id", "question", "impact", "related_features",
             "source", "status", "assumption"],
            f"open_questions[{q_index}]", report,
        ):
            continue
        qid = str(question.get("question_id", ""))
        if not QUESTION_ID_RE.match(qid):
            report.error(f"open_questions[{q_index}] question_id 格式非法: {qid!r}")
        if qid in question_ids:
            report.error(f"open_questions question_id 重复: {qid!r}")
        question_ids.add(qid)
        if question.get("impact") not in IMPACTS:
            report.error(f"open_questions[{q_index}] impact 非法")
        if question.get("status") not in QUESTION_STATUSES:
            report.error(f"open_questions[{q_index}] status 非法")
        if question.get("status") == "open" and question.get("assumption") is not None:
            report.error(f"open_questions[{q_index}] 未关闭的问题 assumption 必须为 null")
        refs = question.get("related_features")
        if not isinstance(refs, list):
            report.error(f"open_questions[{q_index}] related_features 必须是数组")
        else:
            for fid in refs:
                if fid not in feature_id_set:
                    report.error(f"open_questions[{q_index}] 关联不存在的功能点: {fid!r}")
                related_features.add(fid)
        check_source_refs(
            [question.get("source")], doc_norm,
            f"open_questions[{q_index}]", report,
        )

    for feature in features:
        if not isinstance(feature, dict):
            continue
        fid = str(feature.get("feature_id", ""))
        if any(
            isinstance(item, dict) and item.get("impact") == "high"
            for item in feature.get("ambiguities", [])
        ) and fid not in related_features:
            report.warn(f"功能点 {fid} 有高影响歧义，但没有关联的 open_question")

    stats = data.get("stats")
    if isinstance(stats, dict):
        if stats.get("feature_count") != len(features):
            report.error("stats.feature_count 与实际功能点数不一致")
        if stats.get("open_question_count") != len(questions):
            report.error("stats.open_question_count 与实际问题数不一致")

    if isinstance(document, dict):
        doc_hash = str(document.get("doc_hash", ""))
        if doc_hash and not doc_hash.startswith(("sha256:", "md5:")):
            report.warn("doc_hash 建议使用 sha256: 或 md5: 前缀")

    report.print()
    print(
        f"统计: 功能点 {len(features)} 个，规则 "
        f"{sum(len(f.get('business_rules', [])) for f in features if isinstance(f, dict))} 条，"
        f"待确认问题 {len(questions)} 个。"
    )

    if args.report:
        payload = {
            "ok": report.ok(),
            "errors": report.errors,
            "warnings": report.warnings,
            "stats": {
                "features": len(features),
                "rules": sum(
                    len(f.get("business_rules", []))
                    for f in features if isinstance(f, dict)
                ),
                "open_questions": len(questions),
            },
        }
        args.report.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return 0 if report.ok() else 1


if __name__ == "__main__":
    sys.exit(main())
