---
name: med-autopractice
description: 使用 Med Auto Practice（MAP）开始或恢复医生主导的临床工作，包括整理已有病历、准备病程、审阅医嘱、出院质控，以及按当前任务接入本院系统。用户只说“启动 MAP”时也从这里开始。
---

# Med Auto Practice

围绕医生此刻要完成的工作组织资料、提案、审阅和系统回读。以用户显式指定的 `MAP_SOURCE_ROOT` 或本 Skill 目录上两级的插件根为内容根。单独安装 Skill 的宿主使用用户选定的 MAP checkout。切换内容根时用 `python3 scripts/project_status.py --json` 核对包 ID、版本和内容完整性。以下命令从该根执行，读取用户文件时使用其原始路径。

## 开始或继续任务

当宿主支持 MCP / OPL MiniApp 时，优先通过 `scripts/map_mcp.py` 提供的原生工具（`map_site_status`、`map_structure_record`、`map_start_task`、`map_list_tasks`、`map_show_task`、`map_revise_task`、`map_submit_task`、`map_review_task`、`map_reconcile_task`、`map_cancel_task`）操作同一个 `TaskRuntime`，并用 `ui://med-autopractice/review-card` 审阅卡向医生呈现提案摘要、依据溯源、回读与截图证据；不支持 MCP 的宿主沿用下述 CLI 入口。

按用户已经给出的目标选择入口，能做的步骤由你执行。

- **已有任务、草稿或待审医嘱。** 先从原任务存储读回任务和当前版本，呈现待审差异、依据与下一步。公开合成任务用原 `--store`、`--task-id` 调用 `scripts/map_runtime.py show`。已登记的站点使用同一命令并传 `--site <已批准的部署目录>`。结果不确定时先查找原提交并独立回读。仅在缺失原任务位置或对象有歧义时请医生定位。
- **已有采集包或病历资料。** 直接在获准工作区整理，按下文“整理已有资料”交付。只有医生要求补取院内来源时才接入对应系统。
- **需要本院系统，或医生只说“启动 MAP”。** 立即使用随包的[医院适配 Skill](../../skills/map-site-adaptation/SKILL.md)，把本轮目标、已知部署位置、可用连接和已有成果带过去。即使用户只说“我想用检验结果写今天的病程”，也主动检查这个任务需要的接入。未给目标时先读已选配置，再用一个具体问题确定第一项工作。
- **明确要求演示或检查安装。** 检查安装用 `python3 scripts/project_status.py --json` 回读身份、版本、内容完整性和能力。明确要看合成医嘱时运行 `python3 scripts/map_demo.py`，说明模拟审批与回读结果。分步体验见[快速上手](../../docs/getting-started.md)。

## 整理已有资料

接手历史病历、审核结构化结果或导出跨病例数据前，先读随包的[历史病历整理与研究数据复核经验](../../agent/knowledge/clinical-record-review.md)。先辨认输入是采集包还是已结构化病历，再按交付用途决定是否补取原文或导出研究长表。

对采集包使用 `scripts/structure_record.py`，保留每项事实的时间、来源和原文。阅读版依次给出结构化病历、问题清单、病历原文。需要跨病例汇总时再导出固定列研究长表及归一化编码。缺项留空，冲突并列，诊断仅按原文归并。复核注记保存在获准的工作目录，`--review-notes` 可将对应条目标为“※需核实”。[病历结构化](../../docs/clinical-record.md) · [研究数据集](../../docs/research-dataset.md)

## 在同一任务中复核

按工作流绑定患者与就诊，记录事实来源、时间和覆盖范围。医学组件基于这份快照产生带版本的候选提案。医生对确切版本批准医嘱或组套变更。通过获准的部署入口提交后，重新读取目标系统的对象、状态与内容，附版本化资源证据或一手截图，交医生接受或修订。临床判断和签署由有资质的医生完成。[任务与恢复契约](../../docs/agent-contract.md)

`scripts/map_runtime.py` 用 `--store` 跑合成任务，用 `--site` 选择已登记的私有部署。站点由用户或已批准的宿主配置明确选择。连接未就绪时先按医院适配 Skill 处理缺项。把医生的任务和授权引用写入获准目录里的请求，再调用 `start`。按结果展示缺失范围、事实依据及拟变更。返回 `needs_input` 时，展示已取得的事实，只问 `required_input` 所需的问题。得到医生补充后，以 `refresh --inputs <JSON 文件>` 在同一任务重新准备。医生批准具体版本后，用同一任务的摘要和事实版本提交。验收使用医生核对过的结果摘要。查询、查看进度和批量只读任务沿相同入口进行。[本地部署与请求](../../docs/site-integration.md#接入本院环境)站点工作流的开放状态见[能力目录](../../contracts/capabilities.json)，部署配置和操作资格见[医院适配 Skill](../../skills/map-site-adaptation/SKILL.md)。

## 按需使用知识和开发资料

需要通用 Markdown 来源时使用 `scripts/map_knowledge.py --workspace <workspace> sources`（对应 Framework v2 `opl workspace sources`）。绑定、冻结快照与写回提案走同一入口的 `sources-add`、`snapshot`、`writeback-propose` 或 `writeback-commit`。在启动或修订提案时显式记录 `Proposal.knowledge_refs`。患者记录和站点资料由其原有受控存储保管。[知识来源与部署](../../docs/site-integration.md)

开发工作流、中间件或宿主适配时按需读取[架构](../../docs/architecture.md)、[业务工作流](../../docs/workflows.md)与[医院接入与二次开发](../../docs/hospital-adapters.md#二次开发)。

## 确定性偏移与修饰核验

病历结构化后与入库前，可运行 `python3 scripts/clinical_guard_cli.py verify-spans --note <原文> --items <抽取JSON>` 核验字符偏移（Span Grounding）、“否认/待排/既往/家族史”临床修饰冲突及 ICD-10 编码语法；长 FHIR Bundle 使用 `python3 scripts/clinical_guard_cli.py trim-fhir --bundle <JSON>` 裁剪冗余字段。

## Elastic Execution Tracks & Inline Span Guard (v2.1)

- **Express SOAP Structuring (`express_soap_structuring`)**: For standalone clinical note structuring and SOAP drafting over plain text/JSON, run `clinical_record_structuring` -> `order_and_note_proposal` with `agent/knowledge/clinical_note_exemplars.md` and inline `python3 scripts/clinical_guard_cli.py` verification.
- **Full Clinical Reconcile (`full_clinical_reconcile`)**: Run all 4 stages (`intake_and_deidentification` -> `clinical_record_structuring` -> `order_and_note_proposal` -> `physician_review_and_reconcile`).
- **Zero-Dependency Floor**: Operates offline on plain clinical notes with zero mandatory FHIR/HIS/Persona dependencies; opportunistically activates FHIR bundle trimming and site adaptation (`skills/map-site-adaptation/SKILL.md`) when hospital endpoints are configured.
