/**
 * DSH workflow: 开发文档 → 功能点 → 测试用例 → 评审
 *
 * 设计要点（都是实跑踩坑后定的）：
 * 1. 子 Agent 直接写盘，只回摘要。workflow 的返回值过大会被截断，不能承载全部用例。
 * 2. 单次提取**限制功能点数**（默认 5）。要求“至少 8 个”会把输出撑爆，导致 Schema 校验失败、Agent 返回 null。
 * 3. `args` 可能为空，必须先兜底，否则首行就抛 TypeError。
 * 4. 确定性门禁（规则覆盖、P0 覆盖、重复、占位数据）交给 Python 脚本，模型只负责生成与评审。
 *
 * 调用示例（在 DSH 中调用 workflow 工具）：
 *   meta: { name: "testcase-generation", description: "..." }
 *   args: {
 *     docPath: "testcase-agent/examples/sample-prd.md",  // 相对工作目录
 *     outDir:  "testcase-agent/examples",
 *     runId:   "RUN-20261207-001",
 *     maxDesign: 3          // 本轮为几个功能点生成用例；0 = 全部
 *   }
 */

const input = args || {};
const docPath = String(input.docPath || "");
const outDir = String(input.outDir || "runs").replace(/\/+$/, "");
const runId = String(input.runId || "RUN-LOCAL-001");
const maxDesign = Number(input.maxDesign ?? 0);
const featureLimit = Number(input.featureLimit || 5);

if (!docPath) {
  throw new Error("缺少 args.docPath：请传入开发文档路径（相对工作目录）。");
}

// ---------------------------------------------------------------------------
// Schemas
// ---------------------------------------------------------------------------

const SRC = {
  type: "object", additionalProperties: false,
  properties: { section: { type: "string" }, quote: { type: "string" } },
  required: ["section", "quote"],
};

const INDEX_SCHEMA = {
  type: "object", additionalProperties: false,
  properties: {
    features: {
      type: "array",
      items: {
        type: "object", additionalProperties: false,
        properties: {
          feature_id: { type: "string" },
          title: { type: "string" },
          priority: { type: "string", enum: ["P0", "P1", "P2", "P3"] },
          rule_count: { type: "number" },
        },
        required: ["feature_id", "title", "priority", "rule_count"],
      },
    },
    open_question_count: { type: "number" },
  },
  required: ["features", "open_question_count"],
};

const CASE_SUMMARY_SCHEMA = {
  type: "object", additionalProperties: false,
  properties: {
    feature_id: { type: "string" },
    case_count: { type: "number" },
    rule_ids_covered: { type: "array", items: { type: "string" } },
    types: { type: "array", items: { type: "string" } },
  },
  required: ["feature_id", "case_count", "rule_ids_covered", "types"],
};

const REVIEW_SUMMARY_SCHEMA = {
  type: "object", additionalProperties: false,
  properties: {
    feature_id: { type: "string" },
    score: { type: "number" },
    verdict: { type: "string", enum: ["pass", "revise", "reject"] },
    blocker: { type: "number" },
    major: { type: "number" },
    minor: { type: "number" },
    summary: { type: "string" },
  },
  required: ["feature_id", "score", "verdict", "blocker", "major", "minor", "summary"],
};

// ---------------------------------------------------------------------------
// Step 1：功能点提取（写盘 + 返回索引）
// ---------------------------------------------------------------------------

phase("1. 功能点提取");
log(`读取 ${docPath}，提取至多 ${featureLimit} 个功能点`);

const index = await agent(
  `用文件读取工具读取 ${docPath}（Markdown 开发文档），提取至多 ${featureLimit} 个**核心**功能点。\n\n` +
  `然后**把完整结果写入 ${outDir}/features.json**（UTF-8、格式化 JSON），结构：\n` +
  `{"run_id":"${runId}",\n` +
  ` "document":{"title":"文档标题","source":"${docPath}","doc_hash":"sha256:<可用占位>","version":"文档版本或 unknown","parsed_at":"<ISO8601>"},\n` +
  ` "taxonomy":[{"path":["业务域","模块","子模块"],"description":"..."}],\n` +
  ` "features":[Feature...], "open_questions":[Question...],\n` +
  ` "stats":{"feature_count":N,"open_question_count":M}}\n\n` +
  `Feature 必填字段：feature_id（F-<模块>-NNN）、title、module_path（≥2 级）、\n` +
  `category（business|ui|api|data|permission|integration|config|migration|non_functional）、\n` +
  `change_type（new|modified|removed）、priority（P0|P1|P2|P3）、risk（high|medium|low）、description、\n` +
  `actor[]、preconditions[]、business_rules[{rule_id,text,source{section,quote},testable}]、\n` +
  `inputs[{name,type,required,constraints}]、outputs[]、dependencies[]、source_refs[{section,quote}]、\n` +
  `ambiguities[{question,impact,source}]、confidence（0-1）、status（draft）。\n\n` +
  `硬性要求：\n` +
  `- 每个 Feature 2-5 条 business_rules，rule_id 形如 BR-F-COUPON-001-01。\n` +
  `- source.quote 必须是原文连续片段，section 写章节号（如 "3.1"）；引用必须能在文档里搜到。\n` +
  `- 只写文档明确的内容；边界缺失、状态流转缺失、退款/叠加/并发规则未定义时，写入 ambiguities 并建立 open_questions，assumption 必须为 null。\n` +
  `- 一个功能点 = 一个可独立测试的能力；不同操作拆开，同一操作的多个约束放进 business_rules。\n` +
  `- priority：P0 = 资金/权限/数据一致性/核心主流程。\n\n` +
  `写完后只返回 {"features":[{"feature_id","title","priority","rule_count"}],"open_question_count":M}，不要回传完整 JSON。`,
  { schema: INDEX_SCHEMA, label: "功能点提取", phase: "1. 功能点提取" },
);

if (!index || !Array.isArray(index.features) || index.features.length === 0) {
  throw new Error(
    "功能点提取失败：子 Agent 未返回有效索引。常见原因：文档路径不可读、单次要求的字段过多导致 JSON 被截断。",
  );
}
log(`提取到 ${index.features.length} 个功能点、${index.open_question_count} 个待确认问题`);

const selected =
  maxDesign > 0 ? index.features.slice(0, maxDesign) : index.features;
if (maxDesign > 0 && index.features.length > maxDesign) {
  log(`本轮只处理前 ${maxDesign} 个功能点，其余可在下一轮用 maxDesign/feature_id 继续`);
}

// ---------------------------------------------------------------------------
// Step 2：测试设计（每个功能点一个 Agent，直接写盘）
// ---------------------------------------------------------------------------

phase("2. 测试设计");
const designed = [];

for (const feature of selected) {
  log(`设计用例：${feature.feature_id} ${feature.title}`);
  const summary = await agent(
    `1) 读取 ${outDir}/features.json，定位 feature_id = ${feature.feature_id} 的功能点。\n` +
    `2) 只为这 ONE 个功能点设计测试用例，数量 6-12 条（P0 至少 8 条，P1 4-8 条，P2/P3 2-4 条）。\n` +
    `3) 把结果写入 ${outDir}/cases/${feature.feature_id}.json，结构：\n` +
    `{"run_id":"${runId}","feature_id":"${feature.feature_id}",\n` +
    ` "cases":[Case...],\n` +
    ` "coverage":{"total_cases":N,"positive_cases":n,"negative_cases":n,"boundary_cases":n,"techniques_used":[...],"rules_covered":[...]},\n` +
    ` "notes":[]}\n\n` +
    `Case 必填：case_id（TC-${feature.feature_id}-001 递增）、feature_id、title、\n` +
    `type（functional|negative|boundary|permission|state|security|performance|compatibility|data|integration|usability）、\n` +
    `priority、technique（equivalence_partitioning|boundary_value|decision_table|state_transition|pairwise|error_guessing|role_matrix|concurrency|contract|scenario）、\n` +
    `automation（api|ui|unit|performance|security|manual）、preconditions[]、test_data[{field,value}]、\n` +
    `steps[{step,action,expected}]、expected_result、postconditions[]、\n` +
    `traceability{rule_ids[],source_sections[]}、tags[]、review{status:"pending",score:null,issues:[]}\n\n` +
    `硬性要求：\n` +
    `- 每条 testable=true 的 rule_id 至少被 1 条用例覆盖；rule_ids 只能用该功能点里真实存在的 ID。\n` +
    `- 至少 2 条 functional、2 条 negative、2 条 boundary/state/permission（适用时）。\n` +
    `- test_data 写具体值（10000、10000.01、""、null、2026-12-10 00:00:00），禁止“合法金额/有效日期”。\n` +
    `- expected_result 必须可观察（状态、字段值、错误码、提示文案、接口响应），禁止“功能正常/符合预期”。\n` +
    `- 标题不得重复；coverage 计数必须与 cases 的 type 实际统计一致。\n` +
    `- 文档未定义的错误码、文案、内部字段不得写成确定预期；高影响歧义未答复时，相关用例 tags 加 blocked-by-open-question。\n\n` +
    `4) 只返回 {"feature_id":"${feature.feature_id}","case_count":N,"rule_ids_covered":[...],"types":[...]}。`,
    { schema: CASE_SUMMARY_SCHEMA, label: `用例 ${feature.feature_id}`, phase: "2. 测试设计" },
  );
  if (summary) {
    designed.push(summary);
    log(`  ${feature.feature_id}: ${summary.case_count} 条用例`);
  } else {
    log(`  ${feature.feature_id}: 生成失败，已跳过（可单独重跑）`);
  }
}

// ---------------------------------------------------------------------------
// Step 3：独立评审（写盘 + 摘要）
// ---------------------------------------------------------------------------

phase("3. 用例评审");
const reviews = [];

for (const item of designed) {
  log(`评审：${item.feature_id}`);
  const review = await agent(
    `1) 读取 ${outDir}/features.json 中 feature_id = ${item.feature_id} 的功能点。\n` +
    `2) 读取 ${outDir}/cases/${item.feature_id}.json 的用例包。\n` +
    `3) 严格评审，只找问题、不重写用例，把完整评审写入 ${outDir}/reviews/${item.feature_id}.json：\n` +
    `{"run_id":"${runId}","feature_id":"${item.feature_id}","score":0-100,"verdict":"pass|revise|reject",\n` +
    ` "dimensions":{"coverage":0-30,"correctness":0-25,"executability":0-20,"independence":0-10,"traceability":0-10,"conciseness":0-5},\n` +
    ` "issues":[{"case_id","severity":"blocker|major|minor","type","message","suggestion"}],\n` +
    ` "missing_scenarios":[], "duplicate_groups":[], "approved_case_ids":[], "summary":"..."}\n\n` +
    `评分口径：coverage 30（每条可测试规则是否覆盖、P0 是否有正向/负向/边界/状态/权限）、\n` +
    `correctness 25（预期是否与文档一致、是否臆造未定义的错误码/字段）、executability 20、\n` +
    `independence 10、traceability 10、conciseness 5。score 必须等于各维度之和。\n` +
    `verdict：pass = 总分≥85 且无 blocker；revise = 60-84 或有 major；reject = <60 或有 blocker。\n` +
    `未答复的高影响歧义必须进入 missing_scenarios；被写成确定预期的未定义实现必须记为 issue。\n\n` +
    `4) 只返回 {"feature_id":"${item.feature_id}","score":N,"verdict":"...","blocker":n,"major":n,"minor":n,"summary":"..."}。`,
    { schema: REVIEW_SUMMARY_SCHEMA, label: `评审 ${item.feature_id}`, phase: "3. 用例评审" },
  );
  if (review) {
    reviews.push(review);
    log(`  ${review.verdict} ${review.score}（blocker ${review.blocker} / major ${review.major}）`);
  }
}

// ---------------------------------------------------------------------------
// Step 4：汇总（确定性校验请在 workflow 之外用 Python 脚本跑）
// ---------------------------------------------------------------------------

phase("4. 汇总");

const totals = {
  features: index.features.length,
  designed_features: designed.length,
  cases: designed.reduce((sum, item) => sum + item.case_count, 0),
  reviewed: reviews.length,
  blocker: reviews.reduce((sum, item) => sum + item.blocker, 0),
  major: reviews.reduce((sum, item) => sum + item.major, 0),
  revise: reviews.filter((item) => item.verdict === "revise").length,
  pass: reviews.filter((item) => item.verdict === "pass").length,
  reject: reviews.filter((item) => item.verdict === "reject").length,
};

log(
  `共 ${totals.cases} 条用例；评审 pass ${totals.pass} / revise ${totals.revise} / reject ${totals.reject}；` +
  `blocker ${totals.blocker} / major ${totals.major}`,
);
log(`产物：${outDir}/features.json、${outDir}/cases/、${outDir}/reviews/`);
log("下一步：python3 scripts/validate_cases.py 做确定性门禁，再 export_to_xlsx.py 导出。");

return {
  run_id: runId,
  artifacts: {
    features: `${outDir}/features.json`,
    cases: `${outDir}/cases/`,
    reviews: `${outDir}/reviews/`,
  },
  features: index.features,
  open_question_count: index.open_question_count,
  designed,
  reviews,
  totals,
  next_steps: [
    `python3 scripts/validate_features.py ${outDir}/features.json <源文档>`,
    `python3 scripts/validate_cases.py ${outDir}/features.json ${outDir}/cases`,
    `python3 scripts/export_to_xlsx.py --features ${outDir}/features.json --cases ${outDir}/cases --output ${outDir}/testcases.xlsx`,
  ],
};
