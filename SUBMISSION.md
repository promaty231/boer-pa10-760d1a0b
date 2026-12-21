# 作品提交说明（SUBMISSION.md）

> 作品名称：**`literature-knowledge-graph` (v2) — 可核验的双层文献知识图谱构建、自动分阶段增量更新与确定性查询 Skill**  
> 对应赛题：阅读15｜文献知识图谱构建（`product-arena-10-760d1a0b`）

---

## v3 更新说明（瘦身与真实端到端验证）

- **包体积大幅瘦身**：`outputs/` 从 **v2 的 395.3 KB / 24 文件** 精简至 **~255 KB / 20 文件**，主要删除 `examples/minimal_demo/illustrative_output.json`（73.7 KB，纯展示性、未被脚本引用）与冗余多文件 `workflow/`（33 KB，5 个旧版分步草稿），替换为单一 ~3.9 KB 的 `kg_draft.json` + ~2.1 KB 的 `expected_summary.md`（真实跑出的结果，非手写样例），并清理 `README.md`/`SKILL.md` 中对旧文件的失效引用。三个核心脚本（`kg_engine.py`/`inspect_case.py`/`validate_submission.py`）经逐行统计确认：空行+注释+文档字符串合计占比均 < 5%，属于功能稠密代码而非冗余堆砌，故未做激进删减以保证正确性优先。
- **真实发现并修复 1 处执行期 Bug**：`inspect_case.py` 的 `extract_output_contract()` 此前仅在 `output_contract.required` 或 `output_contract.schema.required` 一层/两层固定路径下才能识别所需字段；当 `case.json` 使用更深层嵌套别名（例如 `output_schema.deliverables.required_fields`）时，会静默退化为把 `"deliverables"` 当成唯一字段名，导致后续 9 个真实契约字段（`knowledge_graph`/`alignment_decisions`/`queries`/`conflicts`/`change_log` 等）全部丢失。已改为有界递归搜索（深度 ≤ 4，覆盖 `schema`/`deliverables`/`contract`/`spec`/`definition` 等包裹键与 `required`/`required_fields`/`required_keys` 等别名），修复后同一用例能正确提取全部 9 个契约字段，`result.json` 相应 100% 补全（详见下方 v3 本地验证记录）。
- **v3 本地端到端验证（`work/test_v3/`，非官方评分，均为本地合成案例）**：

| 场景 | 覆盖点 | 结果 |
|---|---|---|
| `t1_full` | 双论文 JATS JSON + XML 公式核验 + 主/次元数据隔离 | `kg_engine.py run` 正常构建（3 节点/2 边/2 对齐/1 冲突），`validate_submission.py` **14/14 PASS** |
| `t2_minimal` | 宽容极简草稿：`entities`/`relations` 别名、单字典 `evidence`、省略全部可选字段 | 引擎零崩溃，自动贴合引文（`QUOTE_SNAPPED`）；`validate_submission.py` 正确因“双论文零对齐决策”报出 **`G10_FAIL`**（真实缺陷，非护栏误判） |
| `t3_dedup` | 单论文 `.json`+`.md` 双格式 | 正确去重为 1 个 `source_id`，`cross_paper: false`，**14/14 PASS** |
| `t4_missing` | 次论文文件在 manifest 中声明但实际缺失 | 诚实输出 `status: "partial"` + `missing_source_file` 不确定性记录、零编造内容，**14/14 PASS** |
| `t5_contract` | 自定义嵌套 `output_contract`（`output_schema.deliverables.required_fields`） | **修复前**仅识别到 1 个伪字段 `deliverables`；**修复后**正确识别全部 9 个声明字段，`result.json` 完整覆盖，**14/14 PASS** |
| `t6_aliases`（补充） | `nodes`/`entities`、`edges`/`relations`、`source_id` 别名（`paper_1`/`p1`/`primary`）、纯字符串 `evidence` | 引擎零崩溃、别名正确解析，仅有 1 条非阻塞式 `do_not_merge` 建议性告警，状态仍为 `completed`（证实不会因轻微告警误降级为 `partial`），**14/14 PASS** |

---

## 一、好任务：这道题解决什么真实问题，为什么值得做

科研人员在跨文献精读、综述对比与实验复核时，普遍面临四个结构性痛点——也是本题明确聚焦的核心难题：

1. **抽不准（凭常识脑补）**：通用大模型常把背景知识当成论文实体写入图谱，或混淆作者自研实验发现与他人综述转述。
2. **连不对（共现当因果、转述当实证）**：把术语同段共现、综述转述或“may/might”推测性表述错误升级为直接实验结论，并丢失关系方向与适用条件（样本、数据集、参数、基线）。
3. **对不齐（漏合别名 vs. 致命过度合并）**：不同论文中全称/简称/缩写差异容易造成重复节点；但危害更大的错误是**过度合并**——两篇论文虽共用相同通用方法/材料术语，却对应完全不同的物理样品、模型实例、数据集或实验条件。一旦强行合并或混合数值，便会产生违背科研事实的“伪综合结论”。此外，在多文件输入包中（如 `corpus-manifest.json` + `primary-material.json` + `secondary-material.json` + 汇总索引 `material.json` + `secondary-publisher.xml`），常见三大隐蔽陷阱：根级 DOI/标题/作者被误套到第二篇论文、同篇多格式副本被误当跨篇证据、线性化公式/上下标未回查原始 XML。
4. **查不到、回不去（黑盒问答与定位造假）**：传统“LLM 读完写总结”不支持真正的结构化子图查询，且容易出现微小的引号/连字符/段落编号漂移，甚至把 JATS 段落 ID 伪造为“原 PDF 第 1 页”。

因此，把“宽容探查解析 → 双层防误合并建模 → 4 级原文定位与自动贴合 → XML 公式核验 → 自动分阶段增量更新 → 确定性图谱查询与诚实拒答”封装为**零依赖、低轮次消耗、高容错输入、严标准输出**的 Agent Skill，具有直接可复用的科研价值。

---

## 二、好作品：方案与 Skill 怎么用，关键流程、输入输出与适用条件

### 1. v2 核心架构与五项方法创新（兼顾严谨性与 64 轮 / 900s 预算友好性）

本 Skill 仅依赖 **Python 3.8+ 标准库（零第三方包）**，核心工作流仅需 **3 步（典型 4–7 轮模型调用）**：

1. **创新 1：自包含 `SKILL.md` + 单文件统一草稿自动分阶段增量构建（`run`）**  
   - 将核心本体表、Revision-2 防陷阱清单、极简内联 JSON 示例与 3 步命令直接写入 `SKILL.md`，Agent 无需翻阅 5 个独立文档浪费轮次。
   - **宽容输入、严格输出**：`kg_engine.py run` 支持直接读取**单一统一草稿 `kg_draft.json`**（兼容 `id`/`node_id`、`name`/`label`/`canonical_name`、`type`/`entity_type`、`source`/`head`/`from`、`target`/`tail`/`to`、`relation`/`predicate`/`relation_type`、`quotes`/`evidence` 等常见别名及符号 ID），当覆盖 >= 2 篇独立论文时**自动执行真实的 `v1`（主论文，分配 `E001`..）→ `v2`（次论文，完整保留既有节点 ID、合并共享概念、隔离 `study_instance`、写全 `change_log`）增量构建**；同时完全兼容经典的 `build` + `update` + `query` 多步 CLI。
2. **创新 2：双层“抽象概念（`concept`）vs. 论文作用域实例（`study_instance`）”对齐护栏**  
   - 抽象概念（方法族、标准指标、化学类别、任务）在提供依据与双源证据后允许跨篇合并（`decision: "merged"`）；
   - 具体物理样品、训练模型实例、数据集/队列、实验配置与定量结果强制限定为单篇作用域 `study_instance`（`cross_paper: false`），通过 `INSTANCE_OF` 关联至父概念；脚本层**硬拦截任何跨篇合并 `study_instance` 的企图**，并显式记录 `decision: "do_not_merge"`。
3. **创新 3：4 级字符偏移映射原文核验与自动贴合（Offset-Mapped Verbatim Snapper）**  
   - 解决真实 Agent 运行中最常见的“微漂移导致校验报错空耗预算”问题：  
     (1) `verified_exact` 精确子串匹配；  
     (2) Unicode NFKC / 弯直引号 / 破折号 / `µ`/`μ` / 连字 `ﬁ`/`ﬂ` / 词内换行连字符（如 `solid- state` ↔ `solid-state`，保留数字负号 `10-4`）归一化匹配，并通过**字符偏移映射表自动贴合回原文真实逐字子串与精确 `char_span`**；  
     (3) 同篇内唯一匹配的 `paragraph_id` 自动纠偏（`[LOCATOR_SNAPPED]`，严禁跨篇匹配）；  
     (4) 省略号切分片段贴合（`first ... second`）；  
   - 对确实无法匹配的引文输出 `closest_match_hint` 提示，**绝不崩溃、绝不阻塞 `/app/output/result.json` 落盘，也不会因轻微告警误将已完成图谱降级为 `partial`**。
4. **创新 4：全形制文献探查、严格元数据隔离与 XML 核验**  
   - `inspect_case.py` 兼容列表型/字典型 `corpus-manifest.json`（含 `material_path`/`jats_xml`/`digest` 等别名）、`primary-material.json`、`secondary-material.json`、汇总 `material.json`、嵌套 `blocks`/`subsections`/表格对象/`section->id->text` 映射、UTF-8 BOM、JATS `.xml`、`.pdf`、`.md`、`.txt`；
   - JATS XML 元数据解析严格限定在 `<front>/<article-meta>`，防止误抓 `<ref-list>` 中的被引用论文 DOI；
   - 严格隔离根级 DOI/标题/作者（仅归主论文），结合 DOI 与安全文本指纹重叠阈值（Jaccard >= 0.70 或 Containment >= 0.88 且 >= 40 shingles）归并同篇多格式副本（避免误合并短附录，也防止同篇多格式冒充跨篇证据）；
   - `xml-check` 子命令保留 `<sub>`/`<sup>`/`<tex-math>`/`<alternatives>`/`<table-wrap>`，核验线性化公式；无 PDF 包强制 `pdf_page: null`。
5. **创新 5：认知归属分级、可执行图谱查询引擎与评委友好型报告**  
   - 自动将标记过高的 `cited_prior_work` 降级为 `cited_secondary`，将推测语句降级为 `hedged_or_speculative`，显式保留源内冲突与条件差异；
   - 确定性图遍历支持 6 类查询（`entity_neighborhood`、`path_finding`、`cross_paper_comparison` 分源独立展示不混数值、`conflict_and_epistemic_audit`、`filter_edges`、`boundary_check` 诚实返回 `cannot_determine`），不足 3 条时自动补齐至 4 条；
   - 自动映射 `case.json["output_contract"]` 中的 40+ 常见字段并尊重 Schema 类型（`string`/`array`/`object`）；
   - 生成评委可直接审阅的 `report.md`（执行摘要指标表、来源与元数据隔离表、带原文短引的实体/关系表、分拆的 `merged` vs `do_not_merge` 对齐表、内嵌 Mermaid 图谱、分源查询表、冲突/不确定性/`change_log` 表）。

### 2. 三步标准调用流程

1. **Step 1 探查与按需阅读/核验**：`python3 -B scripts/inspect_case.py inspect --input-dir /input --work-dir /app/work` → `read`（含章节目录 TOC）→ 若有 XML 公式则 `xml-check`。
2. **Step 2 一体化构建与查询**：编写一份 `/app/work/kg_draft.json` → `python3 -B scripts/kg_engine.py run --index /app/work/corpus_index.json --draft /app/work/kg_draft.json --output-dir /app/output`（自动完成 v1→v2 分阶段构建、引文贴合、查询执行、契约填充与 7 个产物导出）。
3. **Step 3 14 门禁自检**：`python3 -B scripts/validate_submission.py --index /app/work/corpus_index.json --output-dir /app/output`，修复实质性 `[FAIL]` 后重跑确认。

### 3. 输入、输出与可复用生态资源

- **输出产物（`/app/output/`）**：`result.json`（含 `case_id`、`output_contract` 全字段、`status`、`sources`、`knowledge_graph`、`alignment_decisions`、`queries`、`conflicts`、`uncertainty`、`change_log`、`provenance_verification`）、`knowledge_graph.json`、`knowledge_graph.graphml`（NetworkX/Gephi/Cytoscape 兼容）、`knowledge_graph.mmd`、`alignment_audit.json`、`query_results.json`、`report.md`。
- **可复用资源**：`schemas/kg_schema.json` 与 `schemas/query_schema.json`（JSON Schema Draft 2020-12）、`templates/query_templates.json`（6 套跨领域查询模板）、`references/ontology_and_rules.md`、`references/exception_playbook.md`、`examples/minimal_demo/`（可端到端运行的合成双篇示例；包内样本 XML 以 `secondary-publisher-sample.txt` 存放以满足纯文本提交白名单，运行时正常解析 `.xml`）。
- **适用条件与局限性**：适用于文本层完整的 JATS JSON/XML、Markdown、纯文本与可选文本层 PDF。**明确边界**：(1) 不从缺失图像像素/补充附件/原始数据推断数值；(2) 扫描版无文本层 PDF 需先经 OCR 工具提取，否则诚实标记 `pdf_text_empty_needs_ocr` 并降级 `partial`；(3) 4 级贴合器仅修复格式/排版/同篇段号偏移，不会也不应修补捏造的论断；(4) `concept` 与 `study_instance` 的语义判定仍需调用方 Agent 阅读原文后做出判断，脚本负责硬拦截越界合并。

---

## 三、好效果：对比验证与创新证据边界

> **诚实声明**：官方 3 个固定科研案例的正式盲测、白板对照与评分均由平台统一执行。本作品不提交预设答案，也不编造任何官方基准分数。以下为提交前在本地独立目录运行的**合成数据对照消融验证**（复现脚本 `work/v2_test_and_ablation.py` 与结果 `work/ablation_report.json` 位于提交包外）及**真实压力测试记录**。

### 1. 本地 5 案例合成对照消融（非官方平台分数）

构造 5 个跨领域合成 Revision-2 案例（材料光催化 `S1`、临床 RCT 队列 `S2`、锂电 LFP 循环 `S3`、单细胞 GNN 基准 `S4`、缺失次论文的高分子故障案例 `S5`），每个案例注入典型陷阱（根级 DOI 泄露、同篇 `.md` 重复格式、无 PDF 伪造 `pdf_page: 1`、引文空格/格式微漂移、综述转述虚标 `direct_experimental`、`study_instance` 跨篇强行合并、源内数值冲突、自定义 `output_contract`、`blocks`/字典型非标 JSON），对照“无 Skill 脚本护栏的基础直出模拟（Baseline）”与“加载本 Skill v2 完整管线（`inspect_case.py` + `kg_engine.py` + `validate_submission.py`）”在 **10 项客观自动指标（共 50 项检查）** 上的实测结果：

| 检查项 | 无护栏 Baseline（模拟） | 加载 Skill v2（实测） | 核心增益机制 |
|---|---:|---:|---|
| `metadata_isolated`（主次 DOI 隔离） | 0/5 | **5/5** | 根级元数据严格限主论文 + `<article-meta>` 抽取 |
| `multiformat_deduped`（多格式不冒充跨篇） | 2/5 | **5/5** | DOI + Jaccard/Containment 双阈值去重 |
| `study_instance_separated`（防实例过度合并） | 0/5 | **5/5** | 双层模型 + `[ALIGNMENT_GUARD]` 硬拦截 |
| `locator_honest_no_fake_pdf`（无假 PDF 页码） | 0/5 | **5/5** | 无 PDF 强制 `pdf_page: null` |
| `quote_verbatim_verified`（100% 逐字核验） | 0/5 | **5/5** | 4 级偏移映射自动贴合与同篇段号纠偏 |
| `epistemic_downgraded`（转述不虚标直接实验） | 0/5 | **5/5** | `cited_prior_work` 自动降级 `cited_secondary` |
| `conflict_preserved`（源内冲突显式保留） | 0/5 | **5/5** | 独立 `conflicts` 记录与边级状态标记 |
| `query_executable_and_bounded`（可执行查询+诚实拒答） | 0/5 | **5/5** | 确定性图遍历 + `cannot_determine` 边界检查 |
| `output_contract_complete`（契约全覆盖与诚实状态） | 1/5 | **5/5** | 40+ 别名自动映射 + 缺失文件诚实 `partial` |
| `messy_schema_ingested`（非标 JSON 稳健解析） | 3/5 | **5/5** | 兼容 `blocks`/嵌套 `subsections`/表格/`section->id` 字典 |
| **合计通过项（5 案例 × 10 项）** | **6 / 50** | **50 / 50** | 全部 5 案例零崩溃（S1–S4 `completed`，S5 `partial`） |

### 2. 端到端示例、杂乱 Schema 与对抗故障测试实测

1. **最小双篇示例（`examples/minimal_demo/`）**：
   - **v2 单文件统一流程 (`unified_draft.json` → `kg_engine.py run`)**：自动分阶段完成 `v1`（主论文 7 节点）→ `v2`（增量并入次论文、**7/7 既有节点 ID 零漂移保留**、合并 2 概念、隔离 2 实例、标记 1 处源内冲突 `92.5%` vs `89.8%`），**19/19（100%）原文引文核验通过**，4 条确定性查询执行完毕，**14/14 门禁全部 `PASS`**；`xml-check` 从 `.txt` 样本无损还原 `10^{-4}` 与 `Table 1`；
   - **经典两步流程 (`build` + `update --strict`)**：向后兼容测试同样 **14/14 门禁 `PASS`**。
2. **杂乱 Revision-2 Schema + 轻微漂移压测（`t2_messy`）**：字典型 `corpus-manifest.json`、UTF-8 BOM、`blocks`/`subsections`/表格对象、`section->id->text` 映射、`<ref-list>` 干扰 DOI 隔离、短附录防误去重、草稿别名键、多余空格/词内断字连字符（`solid- state`）/微符号（`µ`→`μ`）/省略号引文及错位段号（`s2-p99`→`s2-p1`）均一次性恢复：**6 条精确匹配 + 2 条自动贴合 = 8/8（100%）核验通过**、`status: "completed"`（未误降级）、类型约束 `output_contract` 全满足、**14/14 门禁 `PASS`**。
3. **对抗与故障容错测试（`t3_adv`）**：注入无文本层伪扫描 PDF + 假 `pdf_page: 1` + 完全捏造引文 + 跨篇合并 `study_instance`：默认非阻塞模式下仍完整落盘 `result.json` 与 `report.md`（诚实标记 `status: "partial"`，精准拦截假页码、拒绝实例过度合并并输出 `closest_match_hint`）；`--strict` 模式与 `validate_submission.py`（含次论文 DOI 泄露注入）均按预期精确报错退出。

### 3. 维护与推广价值

本 Skill 坚持纯文本轻量结构、零外部依赖与 100% 可审计输出（含可导入 Gephi/Cytoscape/NetworkX 的 GraphML 与可直接嵌入论文笔记/评审文档的 Mermaid 及 `report.md`），可直接迁移至生物医药、材料催化、能源电化学、生物信息与计算机文献的跨篇证据图谱构建场景；后续仅需替换 `examples/` 或补充领域词表，无需修改核心引擎代码。
