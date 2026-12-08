#!/usr/bin/env python3
"""把 workflow 的原始输出拆成可直接校验/导出的目录结构。

用法：
    python3 scripts/split_workflow_output.py \
        --input examples/raw-workflow-output.json \
        --output examples
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def main() -> int:
    parser = argparse.ArgumentParser(description="拆分 workflow 输出")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    data: Any = json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("workflow 输出根节点不是对象")

    out = args.output
    cases_dir = out / "cases"
    reviews_dir = out / "reviews"
    cases_dir.mkdir(parents=True, exist_ok=True)
    reviews_dir.mkdir(parents=True, exist_ok=True)

    features = {
        "run_id": data.get("run_id", ""),
        "document": data.get("document", {}),
        "taxonomy": data.get("taxonomy", []),
        "features": data.get("features", []),
        "open_questions": data.get("open_questions", []),
        "stats": {
            "feature_count": len(data.get("features", [])),
            "open_question_count": len(data.get("open_questions", [])),
        },
    }
    (out / "features.json").write_text(
        json.dumps(features, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    for bundle in data.get("case_bundles", []):
        feature_id = bundle.get("feature_id", "unknown")
        (cases_dir / f"{feature_id}.json").write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    for review in data.get("reviews", []):
        feature_id = review.get("feature_id", "unknown")
        (reviews_dir / f"{feature_id}.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    (out / "quality-gate.json").write_text(
        json.dumps(data.get("quality_gate", {}), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"已拆分到: {out}")
    print(f"功能点: {len(features['features'])} 个")
    print(f"用例包: {len(data.get('case_bundles', []))} 个")
    print(f"评审: {len(data.get('reviews', []))} 个")
    print(f"质量门禁: {data.get('quality_gate', {}).get('passed')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
