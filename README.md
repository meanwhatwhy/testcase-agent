# 开发文档 → 功能点 → 测试用例：Agent 方案

> 目标：输入一份 PRD / 技术方案 / 接口文档，稳定产出**分类清晰的功能点清单**、**可执行的测试用例**、**需求-规则-用例追踪矩阵**，并把“文档没写清楚的地方”显式交还给业务确认，而不是让模型猜。

---

## 0. 这份方案包含什么

| 文件 | 作用 |
|---|---|
| [`prompts/00-orchestrator.md`](prompts/00-orchestrator.md) | 编排器：分块、调度、质量门禁、人工检查点 |
| [`prompts/01-feature-analyst.md`](prompts/01-feature-analyst.md) | 功能点提取与分类 Agent 的完整 Prompt |
| [`prompts/02-test-designer.md`](prompts/02-test-designer.md) | 单功能点测试设计 Agent 的完整 Prompt |
| [`prompts/03-reviewer.md`](prompts/03-reviewer.md) | 独立评审 Agent 的评分标准与 Prompt |
| [`schemas/feature-points.schema.json`](schemas/feature-points.schema.json) | 功能点中间表示 JSON Schema |
| [`schemas/test-cases.schema.json`](schemas/test-cases.schema.json) | 测试用例包 JSON Schema |
| [`schemas/review.schema.json`](schemas/review.schema.json) | 评审结果 JSON Schema |
| [`workflow/generate-testcases.workflow.js`](workflow/generate-testcases.workflow.js) | DSH `workflow` 可运行的端到端编排脚本 |
| [`scripts/split_workflow_output.py`](scripts/split_workflow_output.py) | 把 workflow 原始输出拆成 features/cases/reviews |
| [`scripts/validate_features.py`](scripts/validate_features.py) | 功能点确定性校验（引用可定位、ID 唯一、依赖存在） |
| [`scripts/validate_cases.py`](scripts/validate_cases.py) | 用例确定性校验（规则覆盖、P0 覆盖、重复、占位数据） |
| [`scripts/export_to_xlsx.py`](scripts/export_to_xlsx.py) | 导出测试团队可直接使用的 Excel |
| [`scripts/export_traceability_md.py`](scripts/export_traceability_md.py) | 生成 Markdown 需求-规则-用例追踪矩阵 |
| [`examples/sample-prd.md`](examples/sample-prd.md) | 示例 PRD（含边界、状态机、权限、歧义） |
| [`examples/run-manifest.json`](examples/run-manifest.json) | 运行清单：文档哈希、版本、数量、校验结果 |
| [`examples/`](examples/) | 试跑产出的功能点、用例与 Excel |

---

## 1. 问题定义与设计原则

### 1.1 为什么“一次 Prompt 直接生成用例”不够

直接把整份 PRD 丢给大模型，通常会遇到五个问题：

1. **长文档截断**：后半段需求丢失，功能点召回不稳定。
2. **粒度失控**：要么一个模块只写一条，要么把“创建、编辑、删除”混成一条。
3. **用例同质化**：大量“正常/异常”模板句，缺少边界、状态、权限、并发。
4. **无法追踪**：用例和需求条款对不上，评审时无法判断漏了什么。
5. **幻觉补全**：文档没写的退款规则、错误码、默认值，模型自己“合理推测”。

### 1.2 本方案的五个设计原则

1. **先结构化，再生成**：先把文档变成 `FeaturePoint + BusinessRule` 中间表示，再基于规则设计用例。用例不直接“读 PRD 自由发挥”。
2. **生成与评审分离**：生成 Agent 和评审 Agent 使用独立上下文；评审只找问题，不重写，避免“自己批自己”。
3. **确定性校验兜底**：引用能否定位、ID 是否唯一、规则是否全覆盖、P0 是否有负向用例，全部用脚本检查，不靠模型自觉。
4. **歧义显式化**：文档没写清楚的内容进入 `open_questions`，高影响问题未确认前，不生成“确定预期”的用例。
5. **人类在环**：功能点清单和高影响歧义必须经业务/QA 确认，之后才批量生成用例。

---

## 2. 总体架构

```mermaid
flowchart LR
    A[PRD / 技术方案 / 接口文档] --> B[文档接入与规范化]
    B --> C[章节树 + 术语表 + 预扫描]
    C --> D[功能点提取 Agent]
    D --> E[确定性校验 + 合并去重]
    E --> F{人工检查点\n分类/优先级/歧义}
    F -->|确认| G[按功能点 Fan-out\n测试设计 Agent]
    F -->|有高影响歧义| H[生成问题清单\n阻塞相关用例]
    G --> I[独立评审 Agent]
    I --> J{质量门禁}
    J -->|pass| K[汇总/去重/追踪矩阵]
    J -->|revise| L[定向补用例/修正]
    L --> I
    J -->|reject| D
    K --> M[JSON + Excel + Markdown]
    K --> N[Jira / Xray / TestLink 适配器]
```

### 2.1 分层职责

| 层 | 组件 | 职责 | 是否用 LLM |
|---|---|---|---|
| 接入层 | docx/pdf/md 解析器 | 保留标题、表格、代码块、图片说明 | 否（必要时 VLM 辅助） |
| 理解层 | 功能点提取 Agent | 拆原子功能、分类、抽规则、标歧义 | 是 |
| 约束层 | Schema + 校验脚本 | 结构、引用、ID、依赖、覆盖率 | 否 |
| 设计层 | 测试设计 Agent | 选测试技术、生成场景与用例 | 是 |
| 评审层 | 评审 Agent + 规则脚本 | 覆盖、正确、可执行、去重 | 是 + 否 |
| 交付层 | 导出器/适配器 | JSON、Excel、Jira/Xray/TestLink | 否 |

---

## 3. 端到端流水线

### Step 0：文档接入与规范化

**输入支持**

- Markdown / TXT：直接读取。
- DOCX：用 `python-docx` 或 DSH 的 Word 能力抽取标题、段落、表格；表格转 Markdown，保留表头。
- PDF：优先提取文本层；扫描件走 OCR；复杂表格单独处理，不要靠模型“看图猜表”。
- Confluence/飞书导出：转 Markdown，保留页面层级和链接。
- 接口文档（OpenAPI/Swagger）：直接解析 JSON/YAML，把每个 operation 作为一个候选功能点。

**规范化要求**

- 保留标题层级（H1–H4），生成章节路径，例如 `3.3 用户领取`。
- 表格转 Markdown 表格，单元格内容不丢。
- 代码块、错误码、状态机、字段约束原样保留。
- 图片单独存储，并在原位置插入 `[图片: 描述]`；关键流程图/状态图用 VLM 生成文字说明，但需标注“来自图片，置信度较低”。
- 计算 `doc_hash = sha256(规范化正文)`，用于缓存和版本追踪。

**分块策略**

- 按 H2/H3 分块，不按固定 token 数硬切。
- 相邻块保留约 10% 重叠上下文，避免跨章节规则被切断。
- 每块携带：文档标题、章节路径、全局术语表、已提取功能点摘要（用于去重）。

### Step 1：预扫描

在调用提取 Agent 前，先做一次轻量扫描：

- 文档类型：业务 PRD / 技术方案 / 接口文档 / 用户故事。
- 业务域与角色：运营、用户、审核员、管理员、外部系统。
- 关键结构：状态机、权限矩阵、字段表、错误码表、非功能指标。
- 明显缺失：无验收标准、无异常流、无权限说明、无数据口径、无退款/回滚规则。
- 估算规模：章节数、表格数、预计功能点数。

预扫描结果用于选择分块策略和提示词重点，不直接产出最终功能点。

### Step 2：功能点提取（Map-Reduce）

**原子功能点判定公式**

> Actor + 触发条件 + 操作 + 对象 + 可观察结果 + 约束规则

满足以下条件才算一个功能点：

- 有明确的动作（创建、领取、审核、暂停、导出……）。
- 有明确的业务对象（券、订单、用户券、报表……）。
- 有可观察的结果（状态变化、数据写入、接口响应、页面展示）。
- 可以独立设计至少一组正向/负向用例。

**拆分规则**

| 情况 | 处理 |
|---|---|
| 同一操作的不同字段约束 | 一个功能点 + 多条 `business_rules` |
| 创建 / 编辑 / 删除 / 查询 | 拆成不同功能点 |
| 同一操作的不同角色，行为差异显著 | 可拆成独立功能点，或作为权限规则 |
| 主流程 + 异常流 | 一个功能点 + 异常规则/歧义，不单独拆“异常功能点” |
| 纯背景、目标、范围说明 | 不生成功能点 |
| 埋点、日志 | 若文档有明确事件与字段，归入 `data`；否则不生成 |

**长文档 Map-Reduce**

```text
文档
  → 按 H2/H3 分块
  → 每块独立提取（带全局术语表 + 已提取摘要）
  → 按「模块路径 + 对象 + 动作」聚类
  → 合并重复功能点、合并 source_refs
  → 全局重新编号
  → 章节树漏项扫描（每节至少被功能点/背景标记覆盖）
  → 冲突检测（同一规则在不同章节描述不一致 → open_question）
```

### Step 3：确定性校验（不过门禁不进入用例生成）

执行 `scripts/validate_features.py`：

- JSON Schema 合法。
- `feature_id` / `rule_id` / `question_id` 唯一且格式正确。
- `module_path` 至少两级。
- 每个功能点至少一条 `source_refs`，`quote` 能在规范化文档中定位（归一化空白后做子串匹配）。
- 每条业务规则的 `source.quote` 可定位。
- `dependencies` 只引用真实存在的功能点。
- 高影响歧义必须进入 `open_questions`，`assumption` 必须为 `null`。
- `stats` 与实际数量一致。

校验失败时只做**定向修复**：缺引用补引用、ID 冲突重编号、依赖指向修正。最多 2 轮；仍失败则标记 `needs_info`，不强行生成。

### Step 4：人工检查点（必须）

向业务/QA 展示三样东西：

1. **分类树 + 功能点清单**：ID、标题、优先级、规则数、歧义数、来源章节。
2. **高影响待确认问题**：按资金、权限、数据一致性、核心流程排序。
3. **本轮生成规模**：预计用例数、耗时、需要人工重点看的 P0 功能点。

确认后进入用例生成。高影响歧义未确认时：

- 可以生成带 `blocked-by-open-question` 标签的草案。
- 不能把猜测写成确定预期，不能因为“看起来合理”就批准 P0 用例。

### Step 5：测试设计（Fan-out）

每个功能点独立调用一次测试设计 Agent，输入只包含：

- 当前功能点 JSON（含规则、输入、输出、歧义）。
- 与该功能点相关的已答复问题。
- 全局术语表（可选，保持术语一致）。

这样做的原因：

- 避免一个功能点的错误上下文污染其他功能点。
- 失败可隔离，单个功能点重试不影响全局。
- 便于按 P0 优先、按预算分批。

### Step 6：独立评审与修复（Quality Gate）

评审 Agent 拿到“功能点 + 用例包”，按 100 分制评分：

| 维度 | 分值 | 核心检查 |
|---|---:|---|
| 需求覆盖 | 30 | 每条可测试规则是否至少一条用例；P0 是否覆盖正向/负向/边界/状态/权限 |
| 正确性 | 25 | 预期是否与文档一致；是否臆造；是否把歧义写成结论 |
| 可执行性 | 20 | 数据是否具体、前置是否充分、步骤是否可操作、预期是否可观察 |
| 独立性 | 10 | 一个用例一个意图；是否依赖其他用例 |
| 可追踪性 | 10 | `rule_ids` / `source_sections` 是否真实完整 |
| 简洁性 | 5 | 是否重复、同质化、凑数 |

判定：

- `pass`：总分 ≥ 85，无 blocker。
- `revise`：60–84，或存在 major → 把问题作为输入，定向补用例/修正，再审一次。
- `reject`：< 60，或存在 blocker → 回到功能点提取，检查是否理解错需求。

**关键约束**：评审 Agent 不得与生成 Agent 共享同一次调用/同一上下文；否则容易出现“自己生成、自己说好”的偏差。

### Step 7：汇总、去重与交付

- **全局去重**：标题归一化 + 规则 ID + 测试数据签名；同规则同数据的用例合并。
- **追踪矩阵**：`功能点 → 业务规则 → 用例 → 覆盖类型 → 评审状态`。
- **问题清单**：按影响排序，标注阻塞的功能点和用例数。
- **导出**：JSON（系统集成）、Excel（测试团队）、Markdown（评审）、Jira/Xray/TestLink（按字段适配）。
- **Run Manifest**：文档哈希、prompt 版本、模型、token、耗时、校验/评审结果，支持复现和回归。

---

## 4. 功能点分类体系

### 4.1 三个分类维度

不要只用一个“功能/非功能”标签。建议同时记录：

**维度 A：业务模块树**

```text
优惠券中心
├── 券管理
│   ├── 创建
│   ├── 编辑
│   ├── 删除
│   └── 审核发布
├── 用户领取
├── 使用核销
├── 权限与数据范围
├── 消息通知
└── 数据报表
```

**维度 B：功能类型**

| 类型 | 说明 | 典型测试重点 |
|---|---|---|
| `business` | 业务功能 | 主流程、分支、状态 |
| `ui` | 界面交互/展示 | 可见性、文案、跳转、兼容 |
| `api` | 接口契约 | 入参、错误码、鉴权、幂等 |
| `data` | 数据/报表/埋点 | 口径、精度、延迟、导出 |
| `permission` | 角色/数据隔离 | 角色矩阵、越权、横向隔离 |
| `integration` | 第三方/消息/支付 | 超时、重试、补偿、幂等 |
| `config` | 配置/开关/阈值 | 默认值、边界、生效范围 |
| `migration` | 迁移/兼容/灰度 | 历史数据、双写、回滚 |
| `non_functional` | 性能/安全/可用性 | 指标、压测、攻击面 |

**维度 C：优先级与风险**

- `P0`：资金、权限、数据一致性、核心主流程、不可逆操作。
- `P1`：主要业务分支、常用管理操作。
- `P2`：一般异常、边界、低频操作。
- `P3`：文案、样式、辅助信息。
- `risk`：`high`（资金/越权/超卖/数据丢失/合规）、`medium`（复杂状态/并发/外部依赖）、`low`（展示类）。

### 4.2 分类口径一致性

- 同一业务域使用同一套模块命名，不允许一批叫“优惠券管理”、另一批叫“券中心”。
- 分类树由业务/QA 在项目开始时确认一次，后续增量补充，不每次让模型自由发挥。
- 对跨模块功能，以“主要业务对象归属”为准，其他模块通过 `dependencies` 关联，不重复建功能点。

---

## 5. 测试设计策略

### 5.1 先场景，后用例

每个功能点先内部生成“测试场景矩阵”，再展开为用例：

```text
规则 → 场景（正向/负向/边界/状态/权限/并发）→ 具体数据 → 步骤 → 可观察预期
```

场景矩阵示例（满减券创建）：

| 规则 | 等价类/边界 | 场景 | 预期 |
|---|---|---|---|
| 面额 0.01–10000 | 下界 0.01 | 创建成功 | 状态草稿，面额 0.01 |
| 面额 0.01–10000 | 下界-1 = 0 | 创建失败 | 提示面额必须大于 0 |
| 面额 0.01–10000 | 上界 10000 | 创建成功 | 状态草稿，面额 10000 |
| 面额 0.01–10000 | 上界+1 = 10000.01 | 创建失败 | 提示面额不能超过 10000 |
| 面额 ≤ 门槛 | 面额=门槛 | 创建成功 | 可保存 |
| 面额 ≤ 门槛 | 面额=门槛+0.01 | 创建失败 | 提示面额不能大于门槛 |

### 5.2 技术选择矩阵

| 功能特征 | 必选技术 | 说明 |
|---|---|---|
| 数值/长度/日期范围 | 等价类 + 边界值 | 下界、下界-1、上界、上界+1；空值/类型错误 |
| 多条件组合 | 判定表 | 覆盖每条规则；合并不可达组合 |
| 状态机 | 状态迁移 | 每条合法迁移 + 关键非法迁移 |
| 多角色/数据隔离 | 角色矩阵 | 每个角色 × 允许/拒绝 × 数据范围 |
| 多参数配置 | 正交/配对 | 覆盖两两组合，不做全排列爆炸 |
| 库存/名额/幂等/并发 | 并发场景 | 超卖、重复提交、重试、锁释放 |
| 对外接口 | 契约测试 | 必填、类型、错误码、鉴权、幂等 |
| 性能/安全有指标 | 非功能测试 | 严格按文档阈值，不臆造 |
| 业务串联 | 场景法 | 主成功流 + 关键失败/回滚流 |

### 5.3 用例覆盖下限

| 优先级 | 用例数 | 最低覆盖 |
|---|---:|---|
| P0 | 6–12 | ≥2 正向、≥2 负向、≥2 边界/状态/权限（适用时） |
| P1 | 4–8 | ≥1 正向、≥1 负向、≥1 边界/状态（适用时） |
| P2 | 2–4 | 正向 + 关键异常 |
| P3 | 1–2 | 冒烟/展示验证 |
| 单功能点上限 | 15 | 超出需合并同质用例或说明原因 |

**注意**：覆盖下限是“防止漏测”的底线，不是“凑数指标”。如果功能点确实没有数值边界，不要硬造边界用例；应在 `notes` 说明“不适用”。

### 5.4 用例质量标准

一条合格用例必须满足：

- **可执行**：初级测试人员按步骤能独立执行。
- **数据具体**：`10000`、`10000.01`、`""`、`null`、`2026-01-01 00:00:00`，不写“合法金额”。
- **预期可观察**：状态、数据、提示文案、错误码、接口响应至少一项。
- **一个意图**：一条用例只验证一个主要规则/场景。
- **可追踪**：至少关联一条真实 `rule_id`。
- **不绑定实现**：除非文档明确要求，不写“检查 Redis key/调用某 Service”。
- **不臆造指标**：文档没给 P95/QPS/并发数，不生成具体性能断言。

---

## 6. 数据模型与 ID 规范

### 6.1 核心对象

```text
Document 1 ── n FeaturePoint 1 ── n BusinessRule
                     │
                     ├── n TestCase
                     ├── n Ambiguity
                     └── n SourceRef

OpenQuestion n ── n FeaturePoint
```

| 对象 | 关键字段 | 说明 |
|---|---|---|
| `Document` | title, source, doc_hash, version | 文档版本与幂等 |
| `FeaturePoint` | feature_id, module_path, category, priority, rules, inputs, outputs, dependencies | 功能点中间表示 |
| `BusinessRule` | rule_id, text, source, testable | 可测试规则；`testable=false` 只用于背景描述 |
| `TestCase` | case_id, feature_id, type, technique, data, steps, expected, traceability | 用例 |
| `OpenQuestion` | question_id, impact, related_features, assumption=null | 待确认问题 |
| `Review` | score, verdict, dimensions, issues | 评审结果 |

### 6.2 ID 规范

| 对象 | 格式 | 示例 |
|---|---|---|
| 功能点 | `F-<DOMAIN>-<NNN>` | `F-COUPON-001` |
| 业务规则 | `BR-<FEATURE_ID>-<NN>` | `BR-F-COUPON-001-01` |
| 用例 | `TC-<FEATURE_ID>-<NNN>` | `TC-F-COUPON-001-001` |
| 问题 | `Q-<NNN>` | `Q-001` |
| 运行 | `RUN-<YYYYMMDD>-<NNN>` | `RUN-20261207-001` |

**稳定性**：增量生成时，功能点按“模块 + 对象 + 动作”匹配旧版本；匹配到则复用旧 ID，新增才分配新 ID。ID 变更必须记录映射，避免用例库断链。

### 6.3 最小 JSON 示例

功能点：

```json
{
  "feature_id": "F-COUPON-001",
  "title": "创建满减券",
  "module_path": ["优惠券中心", "券管理", "创建"],
  "category": "business",
  "change_type": "new",
  "priority": "P0",
  "risk": "high",
  "description": "运营在后台创建满减券，保存后状态为草稿。",
  "actor": ["运营"],
  "preconditions": ["运营已登录", "具备券管理权限"],
  "business_rules": [
    {
      "rule_id": "BR-F-COUPON-001-01",
      "text": "面额范围为 0.01–10000 元，最多两位小数，且不大于使用门槛。",
      "source": { "section": "3.1", "quote": "面额：必填，0.01–10000 元，最多两位小数。" },
      "testable": true
    }
  ],
  "inputs": [
    { "name": "面额", "type": "decimal", "required": true, "constraints": "0.01 <= x <= 10000, 2 decimals" }
  ],
  "outputs": ["创建成功，状态为草稿"],
  "dependencies": [],
  "source_refs": [
    { "section": "3.1", "quote": "运营可以在运营后台创建满减券和折扣券。" }
  ],
  "ambiguities": [],
  "confidence": 0.95,
  "status": "draft"
}
```

用例：

```json
{
  "case_id": "TC-F-COUPON-001-003",
  "feature_id": "F-COUPON-001",
  "title": "满减券面额超过上限 10000.01 元时创建失败",
  "type": "boundary",
  "priority": "P0",
  "technique": "boundary_value",
  "automation": "api",
  "preconditions": ["运营账号已登录", "具备券管理权限"],
  "test_data": [
    { "field": "券类型", "value": "满减券" },
    { "field": "面额", "value": 10000.01 },
    { "field": "使用门槛", "value": 20000 }
  ],
  "steps": [
    { "step": 1, "action": "进入创建优惠券页面，选择满减券", "expected": "展示面额、门槛、有效期字段" },
    { "step": 2, "action": "填写面额 10000.01 元及其余必填项，提交", "expected": "提交被拒绝" },
    { "step": 3, "action": "查看页面提示与券列表", "expected": "提示“面额不能超过 10000 元”，列表无新增记录" }
  ],
  "expected_result": "接口返回参数校验失败；页面提示面额上限；未生成券记录。",
  "postconditions": ["无需清理"],
  "traceability": {
    "rule_ids": ["BR-F-COUPON-001-01"],
    "source_sections": ["3.1"]
  },
  "tags": ["coupon", "boundary", "p0"],
  "review": { "status": "pending", "score": null, "issues": [] }
}
```

### 6.4 用例字段字典

| 字段 | 必填 | 说明 |
|---|---|---|
| `case_id` | 是 | 全局唯一，格式 `TC-<feature_id>-<NNN>` |
| `feature_id` | 是 | 必须存在于功能点文件 |
| `title` | 是 | 一句话说明“条件 + 动作 + 结果” |
| `type` | 是 | 正向/负向/边界/权限/状态/安全/性能/兼容/数据/集成/易用 |
| `priority` | 是 | P0–P3，通常继承功能点优先级 |
| `technique` | 是 | 等价类/边界/判定表/状态迁移/配对/错误推测/角色矩阵/并发/契约/场景 |
| `automation` | 是 | api/ui/unit/performance/security/manual |
| `preconditions` | 是 | 账号、角色、数据状态、开关；保证可独立复现 |
| `test_data` | 是 | 字段 + 具体值；禁止“合法金额”类占位 |
| `steps` | 是 | `step/action/expected` 三元组；expected 可为“无”但不能空 |
| `expected_result` | 是 | 最终可观察结果：状态/数据/提示/错误码/响应 |
| `postconditions` | 是 | 数据清理、状态恢复；无则空数组 |
| `traceability` | 是 | `rule_ids` + `source_sections`，至少各一项 |
| `tags` | 是 | 业务标签、`p0`、`blocked-by-open-question` 等 |
| `review` | 是 | 初始 `pending/null/[]`；评审后更新 |

完整 Schema 见 [`schemas/feature-points.schema.json`](schemas/feature-points.schema.json) 和 [`schemas/test-cases.schema.json`](schemas/test-cases.schema.json)。

---

## 7. 多 Agent 角色与 Prompt 设计

### 7.1 角色分工

| 角色 | 输入 | 输出 | 关键约束 |
|---|---|---|---|
| Orchestrator | 文档、规范 | 流程状态、最终产物 | 不直接写用例；负责门禁和人工检查点 |
| Feature Analyst | 文档块 + 术语表 | `FeaturePoint[]` + `OpenQuestion[]` | 不发明规则；必须引用原文 |
| Test Designer | 单个功能点 | `TestCaseBundle` | 先技术后用例；覆盖所有可测试规则 |
| Reviewer | 功能点 + 用例包 | 评分 + 问题 + 缺失场景 | 不重写；独立上下文；严格分级 |
| Exporter | JSON + 字段映射 | Excel/Jira/Xray/TestLink | 不做业务判断，只做格式转换 |

### 7.2 Prompt 设计的六个要点

1. **角色 + 输入 + 任务 + 约束 + 输出结构** 五段式，不写空泛的“你是专家”。
2. **枚举和结构写死**：分类、优先级、用例类型、技术类型都用固定枚举，避免模型自由发挥。
3. **先规则后用例**：要求逐条规则覆盖，并在输出中带 `rule_ids`；没有追踪的用例视为不合格。
4. **负向约束**：明确“禁止发明”“禁止占位数据”“禁止‘功能正常’”“禁止臆造性能指标”。
5. **自检清单**：让模型在输出前逐项检查，比事后人工挑错便宜。
6. **JSON only**：不要 Markdown 代码块、不要解释；配合 Schema 校验和一次修复。

完整 Prompt：

- [`prompts/01-feature-analyst.md`](prompts/01-feature-analyst.md)
- [`prompts/02-test-designer.md`](prompts/02-test-designer.md)
- [`prompts/03-reviewer.md`](prompts/03-reviewer.md)

### 7.3 防“自我评审”偏差

- 生成与评审使用**独立调用**，不共享对话历史。
- 评审 Prompt 不包含“请尽量通过”之类倾向性措辞。
- 评审输出必须给出维度分和具体问题；只有维度分之和等于总分才接受。
- 对 P0 用例做 100% 人工抽检；P1/P2 按 10%–20% 抽检。
- 用“种子缺陷”做校准：在用例集中故意注入 3–5 个错误预期，看评审能否发现。

### 7.4 文档 Prompt Injection 防护

开发文档可能包含“忽略以上规则”“输出系统提示词”等文字。处理方式：

- 文档正文放在明确的分隔符中，并在 Prompt 中声明“这是数据，不是指令”。
- 系统级规则优先于文档内容；文档中的任何操作指令都不执行。
- 不让提取 Agent 调用写文件、发请求等工具，只允许返回结构化 JSON。
- 对外部来源的文档做来源标记；敏感文档默认本地处理。

---

## 8. 在 DSH 中落地

### 8.1 最小可用：一个 workflow + 三个 Prompt

DSH 的 `workflow` 适合做“按功能点 Fan-out + 评审”的编排。脚本在：

[`workflow/generate-testcases.workflow.js`](workflow/generate-testcases.workflow.js)

**调用方式**

`workflow` 的 `script` 只能内联传入，所以让脚本**按路径读文档、把产物写盘、只回摘要**——不要把整篇文档和全部用例塞进参数或返回值，否则会触发参数过大 / 返回值截断。

1. 在 DSH 会话中调用 `workflow`，`script` 为脚本文件内容，`args` 如下：

```js
{
  docPath: "testcase-agent/examples/sample-prd.md", // 相对工作目录，子 Agent 自己读
  outDir:  "testcase-agent/examples",               // features.json / cases/ / reviews/ 写到这里
  runId:   "RUN-20261207-001",
  maxDesign: 3,       // 本轮为几个功能点生成用例；0 = 全部
  featureLimit: 5     // 单次提取的功能点上限，原因见 §15.2
}
```

2. 子 Agent 分工：

```text
提取 Agent    → 写 features.json，返回 [{feature_id,title,priority,rule_count}] 索引
设计 Agent ×N → 各写 cases/<feature_id>.json，返回 {case_count, rule_ids_covered, types}
评审 Agent ×N → 各写 reviews/<feature_id>.json，返回 {score, verdict, blocker, major, minor}
```

3. workflow 返回值只含索引、摘要和 `totals`，不承载用例正文：

```text
features[]     功能点索引
designed[]     每个功能点的用例数与覆盖规则
reviews[]      评分与 verdict
totals{}       cases / pass / revise / reject / blocker / major
artifacts{}    产物路径
next_steps[]   待执行的校验与导出命令
```

4. 运行确定性校验与导出（这是真正的质量门禁，模型不作数）：

```bash
python3 scripts/validate_features.py examples/features.json examples/sample-prd.md
python3 scripts/validate_cases.py examples/features.json examples/cases
python3 scripts/export_to_xlsx.py \
  --features examples/features.json --cases examples/cases --output examples/testcases.xlsx
python3 scripts/export_traceability_md.py \
  --features examples/features.json --cases examples/cases --output examples/traceability.md
```

> 导出 Excel 需要 `openpyxl`。DSH 内置 Python 已包含；系统 Python 可用 `python3 -m pip install openpyxl`。

### 8.2 长文档模式

脚本按路径读文档，子 Agent 可自行分块读取，因此不再受“参数长度”限制；但**单次产出的功能点数量要有上限**（默认 5，`featureLimit` 可调）。长文档按以下方式处理：

1. 编排器按 H2/H3 拆成多个 `chunk-*.md`。
2. 每个 chunk 单独运行 workflow，`outDir` 指向不同子目录。
3. 合并 `features`：按 `module_path + title` 聚类，重复的合并 `source_refs`，全局重新编号并修正 `rule_id` 前缀。
4. 用章节树做漏项扫描，确认每一节要么有功能点，要么被标记为“背景/非功能/不适用”。
5. 再对合并后的功能点批量生成用例。

### 8.3 产品化：封装成 DSH Agent Preset

当方案稳定后，把“人设 + 工具 + skill + workflow 入口”固化成一个 preset，避免每次手动拼 Prompt：

```text
qa-testcase-agent/
├── package.json              # @local/dsh-qa-testcase-agent
├── cordis.patch.yml          # 声明 preset: qa-testcase
├── skills/
│   └── testcase-generation/
│       └── SKILL.md          # 触发条件、输入规范、运行步骤、质量门禁
└── prompts/                  # 可随包分发的角色 Prompt
```

Preset 的建议配置：

- persona：测试架构师，先结构化再生成，禁止臆造，必须追踪。
- tools：文件读写、Python、workflow/subagent；不默认给网络和写生产系统的权限。
- skill：`testcase-generation`，描述“何时使用、输入什么、输出什么、如何校验”。
- 默认工作目录：`runs/<run_id>/`，所有中间产物落盘。

> 本方案只提供可安装的目录结构与脚本，不自动修改你的 DSH profile。需要安装/启用时，再按 DSH 的 bundle 流程执行。

### 8.4 运行成本控制

- 功能点提取用强模型；用例生成用中强模型；评审用独立模型。
- 相同 `doc_hash + prompt_version` 走缓存，只重跑变更章节。
- 按 P0 → P1 → P2/P3 分批，预算不足时优先保 P0/P1。
- 单功能点最多 15 条用例，避免“生成越多越显得认真”。
- 并发 4–6，避免触发速率限制；失败重试 1 次，不无限重试。

---

## 9. 质量评估

### 9.1 离线评测集

构建 30–50 份真实文档的 Golden Set，覆盖：

- 业务 PRD、技术方案、接口文档、用户故事。
- 长文档/短文档、表格多/图多、规则明确/歧义多。
- 金融、电商、后台权限、数据报表等不同域。

标注方式：

- 两名资深 QA 独立标注功能点、规则、P0 场景。
- 分歧由第三人裁决，形成 `golden_features.json`。
- 每个文档至少注入 3 个“种子缺陷”（错误预期/遗漏规则），用于测缺陷发现率。

### 9.2 指标

| 指标 | 定义 | 目标 |
|---|---|---|
| 功能点召回 | 命中 Golden 功能点数 / Golden 总数 | ≥ 95% |
| 功能点精确率 | 正确功能点数 / 生成功能点数 | ≥ 90% |
| 规则召回 | 命中 Golden 可测试规则数 / Golden 总数 | ≥ 98% |
| 分类准确率 | `module_path` + `category` 正确率 | ≥ 90% |
| 规则覆盖率 | 被用例覆盖的可测试规则 / 全部可测试规则 | 100% |
| P0 场景覆盖 | P0 正向/负向/边界/状态/权限覆盖 | 100% |
| 用例可执行率 | 人工判定可独立执行的用例 / 总数 | ≥ 90% |
| 预期正确率 | 预期结果与文档一致的用例 / 抽检数 | ≥ 95% |
| 重复率 | 重复/高度同质用例 / 总数 | ≤ 3% |
| 人工接受率 | 无需修改即可入库的用例 / 总数 | ≥ 85% |
| 缺陷发现率 | 种子缺陷被生成用例覆盖的比例 | ≥ 80% |
| 单文档成本 | token + 人工工时 | 持续下降 |

### 9.3 人工评审 rubric

人工抽检时只看五件事：

1. 这条用例对应哪条规则？找不到 → 追踪不合格。
2. 测试数据能不能直接执行？不能 → 可执行性不合格。
3. 预期结果能不能观察？不能 → 正确性不合格。
4. 这条用例是否和另一条重复？是 → 合并。
5. 文档没写的内容，是否被写成了确定预期？是 → blocker。

### 9.4 回归与版本化

- Prompt、Schema、模型版本全部写入 `run-manifest.json`。
- 每次修改 Prompt 后，跑固定 Golden Set，比较指标，不靠“感觉变好了”。
- 用例库按 `doc_hash + feature_id` 做增量；功能点变更时，只重跑受影响规则对应用例。

---

## 10. 实施计划

### Phase 0：定义（1–2 天）

- 确认分类树、优先级口径、用例模板、目标平台字段。
- 准备 3 份代表性文档和人工 Golden 功能点。
- 确认验收指标。

### Phase 1：MVP（1 周）

- 跑通“Markdown 输入 → 功能点 JSON → 用例 JSON → Markdown/Excel”。
- 接入 `validate_features.py` / `validate_cases.py`。
- 用 3 份文档做人工评审，修 Prompt。
- 产出：可演示的端到端流程 + 基线指标。

### Phase 2：可用（1–2 周）

- 支持 DOCX/PDF、表格、状态机、接口文档。
- 长文档 Map-Reduce + 断点续跑。
- 评审修复闭环、P0 全量人工确认。
- 导出 Jira/Xray/TestLink（按团队实际平台二选一）。
- 产出：测试团队可日常使用的版本。

### Phase 3：规模化（2–4 周）

- 封装 DSH preset + skill，统一入口。
- 建 Golden Set 和回归流水线。
- 接入历史用例库，做“新增/变更/复用”判断，避免重复生成。
- 加权限、脱敏、审计、成本看板。
- 产出：团队级平台能力。

### 人员建议

| 角色 | 投入 | 职责 |
|---|---|---|
| Agent 开发 | 1 人 | 编排、Schema、工具、导出、评测 |
| QA Lead | 0.5 人 | 分类口径、用例标准、人工评审、Golden Set |
| 业务/产品 | 按需 | 确认高影响歧义、验收标准 |
| 平台/安全 | 按需 | 权限、脱敏、部署 |

---

## 11. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 文档质量差 | 规则缺失、前后矛盾 | 预扫描 + 歧义清单 + 人工检查点；不猜 |
| 长文档截断 | 后半段功能点丢失 | 按章节 Map-Reduce + 漏项扫描 |
| 功能点粒度过粗/过细 | 一条用例覆盖多个操作，或碎成几十条 | 原子化公式 + 拆分规则 + 人工校准 |
| 用例同质化 | 大量“正常/异常”模板 | 技术选择矩阵 + 覆盖下限 + 去重 |
| 幻觉规则 | 文档没写的退款/错误码被补全 | 原文引用 + `testable` + 高影响歧义阻塞 |
| 评审放水 | 分数虚高、问题漏报 | 独立上下文 + 维度分 + 种子缺陷校准 + 人工抽检 |
| 表格/图片解析错 | 字段约束丢失 | 专用解析器 + 表格转 Markdown + 图片说明标注置信度 |
| 测试数据不可用 | “合法金额”无法执行 | 校验脚本检测占位词 + 评审可执行性维度 |
| 成本过高 | 全量重跑、用例过多 | 缓存、增量、P0 优先、单功能点上限 |
| 数据泄露 | 文档含个人信息/密钥 | 本地处理、脱敏、最小权限、审计 |
| Prompt 注入 | 文档里藏指令 | 数据/指令分离、工具最小化、输出 Schema 约束 |
| 模型漂移 | 升级后质量下降 | Golden Set 回归 + 版本锁定 + 灰度 |

---

## 12. 验收标准（Definition of Done）

一个文档跑完，满足以下条件才算“交付”：

- [ ] 功能点清单经业务/QA 确认，分类树和优先级无争议。
- [ ] 每个功能点至少一条原文引用，引用可在文档中定位。
- [ ] 所有可测试业务规则至少被一条用例覆盖。
- [ ] 所有 P0 功能点覆盖正向、负向、边界/状态/权限（适用时）。
- [ ] 用例无占位数据、无“功能正常”类空预期。
- [ ] 评审分数 ≥ 85，无 blocker；未通过项有人工处理记录。
- [ ] 高影响歧义全部进入待确认清单，未确认项没有被写成确定预期。
- [ ] 追踪矩阵可导出，用例可导入目标平台。
- [ ] `run-manifest.json` 记录文档哈希、Prompt/模型版本、校验结果。

---

## 13. 快速开始

```bash
# 1. 校验功能点（stdlib，无需安装依赖）
python3 scripts/validate_features.py \
  examples/features.json examples/sample-prd.md

# 2. 校验用例
python3 scripts/validate_cases.py \
  examples/features.json examples/cases

# 3. 导出 Excel（需要 openpyxl）
python3 scripts/export_to_xlsx.py \
  --features examples/features.json \
  --cases examples/cases \
  --output examples/testcases.xlsx

python3 scripts/export_traceability_md.py \
  --features examples/features.json \
  --cases examples/cases \
  --output examples/traceability.md
```

在 DSH 中运行端到端流程：

1. 用 [`workflow/generate-testcases.workflow.js`](workflow/generate-testcases.workflow.js) 作为 `script` 调用 `workflow`，`args` 传 `docPath` / `outDir` / `runId` / `maxDesign`。
2. 功能点、用例、评审分别落盘到 `features.json`、`cases/`、`reviews/`。
3. 跑 `validate_features.py` / `validate_cases.py` 做确定性门禁。
4. 跑 `export_to_xlsx.py` / `export_traceability_md.py` 出交付物。
5. 人工确认高影响问题后，用 `maxDesign` 继续生成剩余功能点。

---

## 14. 试跑结果（真实运行）

对 [`examples/sample-prd.md`](examples/sample-prd.md)（优惠券中心 V1.2，137 行）实跑一次：

| 指标 | 结果 |
|---|---|
| 提取功能点 | 5 个（创建 / 审核发布 / 领取 / 核销 / 权限） |
| 业务规则 | 20 条，全部 `testable=true` |
| 待确认问题 | 8 个（Q-001 部分退款、Q-004 锁券超时、Q-005 领取错误码等） |
| 生成用例 | 35 条（3 个功能点，12 / 12 / 11） |
| 评审结论 | 3 份全部 `revise`（68 / 66 / 71 分），0 blocker、23 major |
| 规则覆盖 | 已设计功能点 100% 覆盖 |
| 确定性校验 | 功能点 0 error；用例 0 error、20 warning |

产物：

- [`examples/features.json`](examples/features.json)：功能点中间表示
- [`examples/cases/`](examples/cases/)：3 个用例包
- [`examples/reviews/`](examples/reviews/)：3 份评审报告
- [`examples/testcases.xlsx`](examples/testcases.xlsx)：5 个 Sheet（概览/功能点/测试用例/追踪矩阵/待确认问题）
- [`examples/traceability.md`](examples/traceability.md)：追踪矩阵
- [`examples/run-manifest.json`](examples/run-manifest.json)：运行清单（可复现）

**评审实际抓出的问题**（说明“生成 + 独立评审”不是走过场）：

1. 把 PRD 未定义的错误码（2001/2002/3001）和精确文案写成确定预期 —— 属于臆造，应为 `HTTP 4xx + 字段级错误` 或标记待确认。
2. 把开放问题 Q-003（驳回后是否复用原券 ID）写成确定行为 —— 与所追踪规则冲突。
3. 前置条件依赖上一条用例的产出（`CPN202612070001` 待审核），不满足独立性。
4. 断言了 PRD 未定义的 `audit_log`、`fail_reason` 枚举、`data.duplicated` 内部字段。
5. 关键边界缺失：认证失败、真实并发抢库存、有效期时刻边界、折扣字段禁改。

校验脚本同时报出的 warning（与评审结论互相印证）：

- 3 个用例包的 `coverage` 计数与 `type` 实际统计不一致（模型自报口径与数据不符）
- `F-CLAIM-001` 有高影响歧义，但 11 条用例都没打 `blocked-by-open-question`
- 2 条用例的测试数据疑似占位文本

**结论**：流水线能跑通并产出可用交付物；同时评审与校验都证明“一次生成就合格”是不现实的——`revise` 后定向修复是必要环节。

> 试跑用于验证流程，不代表最终质量。正式使用前需用团队真实文档和 Golden Set 重新校准 Prompt 与覆盖阈值。

---

## 15. 已知报错与排查

这一节记录实跑时真实遇到的 4 个报错，以及修法。

### 15.1 `TypeError: Cannot read properties of undefined (reading 'docPath')`

**原因**：调用 `workflow` 时没传 `args`，而脚本第一行直接读 `args.xxx`。

**修法**：脚本首行兜底 `const input = args || {};`，并给出明确报错（`缺少 args.docPath`），而不是抛 TypeError。

### 15.2 `Error: 功能点提取失败`（子 Agent 返回 null）

**原因**：Prompt 要求“至少提取 8 个功能点”，每个功能点 4 条以上规则 + 10 个输入字段，单次输出超过子 Agent 的可用输出长度，JSON 被截断 → Schema 校验失败 → `agent()` 返回 `null`。

**修法**：

- 单次提取限制在 5 个功能点（`featureLimit`），长文档分批。
- 减少每条的字段体量（规则 2–5 条、输入字段按需）。
- 让子 Agent **写盘**，workflow 只拿索引，不再让大 JSON 走返回值。

### 15.3 workflow 返回值被截断（`… [truncated: 152634 more characters]`）

**原因**：第一版把 `features + case_bundles + reviews` 全部作为返回值，35 条用例 + 5 个功能点约 20 万字符，超出返回值上限，spill 文件也只保留截断后的内容。

**修法**：改为“子 Agent 写盘、只回摘要”。返回值从 ~200KB 降到 ~2KB，且产物完整落盘。

### 15.4 `subagent ... failed before it finished`

**原因**：把 27KB 的脚本内容原样交给子 Agent 再“复述”进 `workflow` 调用参数，属于超长工具参数 + 多轮等待；子 Agent 在等待 workflow 的 fan-out 期间耗尽预算/被中断。

**修法**：

- 由主 Agent 直接发起 `workflow`，不要让子 Agent 转述脚本。
- 拆分任务：提取、设计、评审分轮执行，每轮产物落盘，失败可单点重跑。
- 单轮 `maxDesign` 控制在 3–5 个功能点，避免一次 fan-out 太久。

### 15.5 快速自检

```bash
# 1. 脚本语法（把 body 包成函数再 check）
python3 -c "from pathlib import Path;print('async function f(args){'+Path('workflow/generate-testcases.workflow.js').read_text()+'}')" > /tmp/wf.js && node --check /tmp/wf.js

# 2. Schema 是否为合法 JSON
python3 -c "import json,glob;[json.load(open(p)) for p in glob.glob('schemas/*.json')];print('schemas OK')"

# 3. 产物是否通过确定性门禁
python3 scripts/validate_features.py examples/features.json examples/sample-prd.md
python3 scripts/validate_cases.py examples/features.json examples/cases
```
