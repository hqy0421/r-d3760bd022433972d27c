# ClaimTether

离线研究证据审阅工作台。样本为虚构的城市步道热环境研究。需要 Python 3.11 或更高版本，依赖均来自标准库。

```sh
python -m claimtether --port 8080
```

打开 http://127.0.0.1:8080 。原文已填入两条示例结论。拆分后分别保存“成人步道”和“学校步道”的核验范围，并保留配对测量、2°C 阈值。检索最新论文时，成人组的刊行版给出 0.8°C 反证，2.6°C 的观察研究和学校亚组只作为背景。学校组有 3.1°C 及 4.5°F 温差的支持证据。将成人范围改为其他没有相符证据的指标后，系统显示未获支持。勾选背景引文，填写人工裁决理由并保存，可下载带原文和版次的审阅记录。

石径研究也可选预印本，其成人效应为 2.4°C。新版运行会替换工作台上的当前运行，旧审阅仍可经原下载地址打开。文稿编号可在工作台重新打开；文稿、运行、历史审阅默认落在当前目录的 SQLite 文件。用 `--db` 改用指定路径，或用 `--corpus` 指向同格式的自有合成材料。服务面向本地单机研究工作台。

## 等效区间审阅

除“效应至少达到阈值”的单向阈值核验外，工作台支持等效性区间审阅：每条报告的置信区间必须**整体落在预先声明的等效界值之内**才支持等效；触碰边界、跨界、完全在范围外分别呈现，不能混为一谈。

用专用矩阵样例启动（1 个研究、2 个版次、17 条带区间的观察，覆盖四种几何状态、华氏度换算、不同置信水平与不可换算量纲）：

```sh
python -m claimtether --port 8123 --corpus fixtures/equivalence.json --db /tmp/equivalence.sqlite3
```

也可以运行无浏览器的端到端走查，它会在临时库中完成“±2°C 首次裁决 → 人工改用 ±1°C 复评 → 谱系区分 → 导出复算”，并把两份审阅 JSON 写到指定目录（默认临时目录）：

```sh
python3 scripts/equivalence_walkthrough.py /tmp/ct-eq/walk
```

样例库由 `scripts/build_equivalence_fixture.py` 确定性生成（引文偏移与原文严格对齐），可重新生成 `fixtures/equivalence.json`。

### 界值范围（scope）

提交 scope 时加 `"mode": "equivalence"`（或别名 `"eq"`/`"interval"`；只要带界值字段而省略 `mode` 也会自动识别），并提供：

- `confidence`：声明的置信水平，百分制字符串，如 `"95"`、`"95.0%"`（规范化为 `"95"`）；
- `lower` / `upper`：等效界值，十进制字符串，要求 `lower < upper`；也接受对称写法 `margin`/`delta`（展开为 `[-margin, +margin]`）或 `bounds: [lower, upper]`；
- `unit`：界值单位，目前支持 `c`/`f`（温差，同一量纲，按 `1°C Δ = 9/5°F Δ` 精确换算）、`pp`（百分点）、`ratio`/`percent`（相对变化，`ratio×100` 与 `percent` 同尺度）。

原阈值 scope（无 `mode` 且只有 `threshold`）行为完全不变，并自动带 `"mode": "threshold"`。

### 四态判定与正式准入

对每条区间 `[a, b]` 与界值 `[L, U]`（全部用 `Decimal` 精确比较，跨界判定不做浮点近似）：

| 状态 | 几何条件 | 是否支持等效 | 展示色标 |
| --- | --- | --- | --- |
| `contained` 完整包含 | `L ≤ a ≤ b ≤ U` 且两端均不贴界 | 是，唯一支持状态 | 绿 |
| `touching` 触碰边界 | 闭区间端点恰等于界值（含区间整体在内且 `a==L` 或 `b==U`，以及外部点接触 `b==L` / `a==U`） | 否，计为反证 | 琥珀 |
| `crossing` 跨界 | 与范围有重叠但有端点伸出界外 | 否，计为反证 | 橙 |
| `outside` 完全在范围外 | `b < L` 或 `a > U` | 否，计为反证 | 红 |

正式合并（确定性包络 `[min low, max high]`，不是统计元分析）只纳入同时满足以下条件的区间：

1. **置信水平相同**：区间报告的 `confidence` 与 scope 声明值规范化后相等（`95.0%` 与 `95` 视为相同，`90` 不同）；
2. **量纲可换算且维度一致**：温差↔温差、百分点↔百分点、相对变化↔相对变化；`°C` 与 `°F` 属同一温差维度可精确换算，`pp` 与 `c`、`ratio` 与 `pp` 等不可换算；
3. 人群/干预/对照/结局/方法五个 scope 维度标识精确匹配。

不满足者标记为 `background`（背景），带机器可读原因（`confidence_mismatch`、`unit_inconvertible`、`dimension_mismatch`、`scope_mismatch`、`interval_missing`），**不进入**正式计数、包络与裁决闸门；界面上以灰色背景区单独列出。正式候选的关系沿用既有引文闸门：仅 `contained` → `support`，其余三态 → `refute`；因此运行聚合（`supported`/`refuted`/`conflicting`/`unsupported`）、`Workspace.decide` 的冲突要求与不可变审阅落库机制全部复用。

### 下载件与独立复算

`GET /api/reviews/{id}/export` 的导出包在原有“原文锚点（半开区间）+ 段落 SHA-256 + 全部引文跨度”基础上，每条带区间的候选都附 **判定依据** `equivalence.basis`（schema `claimtether.equivalence-basis.v1`），包含：

- **原区间**：`original_interval` 的原始字符串端点、单位、报告置信水平（原样保留，不被规范化覆盖）；
- **换算后的界值与区间**：`conversion` 记录精确换算因子、公共尺度上的区间与界值、以及界值反算到区间单位的 `Fraction` 精确展示值；
- **判定依据**：规则文本、置信水平比对、量纲因子、约十余项 `checks`（每项含表达式、实际值、是否通过）、接触点/跨界点、最终状态与 `supports_equivalence`/`formal_eligible` 及排除原因。

导出时服务端会用**独立的 `Fraction` 换算路径**重算全部依据（`recompute_basis`），并校验记录的换算值与状态一致；任一依据复算失败或谱系不一致，`export_review` 直接抛错、不产出导出。导出包另含 `equivalence_verification`（逐条 stored vs recomputed 状态）；存在前序审阅时还含 `lineage_verification`。

下载到本地的 JSON 可用标准库 CLI 离线复核（不启动服务、不接触数据库）：

```sh
python -m claimtether.publication /path/to/review.json
```

它校验文稿锚点、全部引文跨度/哈希，并重算每条依据；全部一致退出码 `0` 并打印 JSON 报告，发现篡改或不一致退出码 `1`（并打印 `{"ok": false, "error": ...}`），用法错误退出码 `2`。改动导出件里的状态字段或原区间字符串都会被复算捕获。

### 改界值后的证据谱系

审阅记录本身不可变。保存新裁决时，系统自动取同一文稿、同一 claim 的最近一条历史审阅作为前序，把 `diff_reviews(old, new)` 的结果嵌入新审阅的 `lineage.diff`，并在导出时重算核对。区分五类变更：

- `unchanged`：证据与标准都没变；
- `evidence_changed`：**证据本身变了**——原区间数值/置信水平/单位指纹不同，或引文键集合有增删（例如切换到预印本版次）；
- `same_evidence_reclassified`：**同一组区间完全相同，仅界值/置信标准改变**， transitions 逐键给出 old/new 状态与 `same_interval=true`；
- `standard_changed_without_reclassification`：标准变了但各区间状态未变；
- `evidence_and_standard_changed`：两者同时变化。

工作台在保存后把谱系面板渲染到对应结论卡片；也可任意比较两条审阅：

```sh
curl -s http://127.0.0.1:8123/api/reviews/<old_id>/diff/<new_id>
```

返回 `change_kind`、中文 `distinction`、`transitions`（含新旧状态与同一区间标记）、`added_keys`/`removed_keys`，对应 `Workspace.compare_reviews(old_id, new_id)`。

## HTTP 操作

- `POST /api/manuscripts` 接收 `source`，返回文稿、声明和修订号。
- `GET /api/manuscripts/{id}` 恢复工作台。 `GET /api/editions` 列出当前资料库的版次。
- 向 `/api/manuscripts/{id}/claims/{claim}/scope` 提交 `revision` 和结构化字段 `population`、`intervention`、`comparator`、`outcome`、`method`、`unit`、`threshold`。效应约定为“至少达到该值”，阈值以十进制字符串输入。等效模式提交 `mode:"equivalence"`、`confidence`、`lower`、`upper`（或对称 `margin`），详见上文“等效区间审阅”。
- 向同一路径的 `check` 提交 `revision` 和可选 `pins` 字典（论文 ID → 版次 ID）。匹配范围的证据可支持或反驳阈值；不匹配的记录保留为背景。人群和方法等维度按规范标识精确比较，温差、相对变化和百分点分别核验。等效模式下返回 `run.equivalence`：四态计数 `counts`（另含 `formal`/`background` 总数与 `buckets` 分键）、正式候选键 `formal_keys`、背景项 `background`（含排除原因）、合并包络 `merged_envelope`，以及每条候选的 `equivalence.status` 与 `equivalence.basis`。
- 向同一路径的 `review` 提交 `revision`、`run_id`、`verdict`、`reason` 和候选键组成的 `citations`。未获支持可引用背景材料。存在同范围反证时，支持裁决须报告冲突。若该 claim 已有历史审阅，返回的 `review.lineage` 自动携带前序 ID 与谱系 diff。
- `GET /api/reviews/{id}/export` 下载审阅快照。位置是原文的字符半开区间，原段落和 SHA-256 同包保存；等效审阅另含原区间、换算界值、判定依据与 `equivalence_verification`，有前序时含 `lineage_verification`。
- `GET /api/reviews/{old_id}/diff/{new_id}` 比较任意两条不可变审阅，返回证据变化与同一区间改判的分类及逐状态迁移。
- `python -m claimtether.publication <export.json>` 在命令行独立复算下载件的锚点、引文与全部判定依据。

默认适配器从确定性规则生成声明及候选建议。集成方可在构造 `Workspace` 时替换实现 `TextAdapter` 的实例；建议必须来自本次检索，且引文、跨度与证据库一致。候选给出后，适用性判断、审阅落库和导出不依赖生成适配器。

## 基线检查

从仓库根目录执行 `python -m unittest discover -s tests -v`。测试使用临时 SQLite、已提供的样本库和本地 HTTP 端口。

- `tests/` 原有 5 个基线测试覆盖阈值工作流与 HTTP/导出；
- `tests/test_equivalence.py` 新增 18 个测试，覆盖四态几何表（含贴边/外接触点）、置信水平规范化、华氏度精确换算、依据独立复算与篡改检出、scope 别名/自动识别/对称 margin、`fixtures/equivalence.json` 锁定矩阵、临时库上的完整审阅与改界值谱系、版次切换的证据变更区分，以及 HTTP diff 路由和导出校验。

注意请在仓库根目录以 `python3 -m unittest discover -s tests` 运行；`python3 -I` 隔离模式不会把当前目录加入 `sys.path`，会找不到 `claimtether` 包。
