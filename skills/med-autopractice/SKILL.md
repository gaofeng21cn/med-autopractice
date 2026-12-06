---
name: med-autopractice
description: 使用 Med Auto Practice（MAP）开始或恢复医生主导的临床工作，支持零配置病历结构化、可视化仿真医院靶场演练、准备病程、审阅医嘱，以及通过对话式初始化接入本院系统。用户说“启动 MAP”或“初始化 MAP”时从这里开始。
---

# Med Auto Practice (MAP)

围绕医生此刻要完成的工作组织资料、提案、审阅和系统回读。以用户显式指定的 `MAP_SOURCE_ROOT` 或本 Skill 目录上两级的插件根为内容根。

## 首次上手与一键对话式初始化（零命令行负担）

当用户第一次打开说“启动 MAP”、“怎么用”或尚未配置站点时，**不要让用户手敲多条脚本或填写调查表**，直接调用 MCP 工具 `map_setup_wizard(action="inspect")`（无 MCP 宿主时运行 `python3 scripts/map_init.py --tier status`），用一句自然语言提供以下三种即选即用入口：

1. **① 直接整理手头病历或写草稿（零系统接入）**：调用 `map_setup_wizard(action="init_tier0")`，随后直接用 `map_structure_record` 或起草带来源偏移校验的病程草稿。
2. **② 体验内置仿真住院医生站（推荐 1 分钟体验）**：调用 `map_setup_wizard(action="init_sandbox")` 自动完成合成站点装配并热挂载运行时（用户想看真实界面时可提示或运行 `python3 scripts/run_sandbox_his.py --open-browser`），立即为合成患者 `synthetic-p01` 演示起草、审阅卡批准与系统回读全流程。
3. **③ 接入本院测试环境（本机直连或 `kvm-bridge`）**：询问站点代号（如 `ward-pilot`）、通道（`ip_kvm` / `browser_cdp` / `windows_uia`）和近似界面形态（`win32_cs` / `wpf_workstation` / `legacy_web_portal` / `modern_spa_his`），调用 `map_setup_wizard(action="init_hospital", ...)` 在仓库外 `~/.config/med-auto-practice/sites/` 自动生成 `0700` 私有目录，并转入随包的[医院适配 Skill](../map-site-adaptation/SKILL.md) 完成教学打点录制。

## 开始或继续临床任务

当宿主支持 MCP / OPL MiniApp 时，优先通过 `scripts/map_mcp.py` 暴露的原生工具（`map_setup_wizard`、`map_import_recorded_steps`、`map_site_status`、`map_structure_record`、`map_start_task`、`map_list_tasks`、`map_show_task`、`map_revise_task`、`map_submit_task`、`map_review_task`、`map_reconcile_task`、`map_cancel_task`）操作同一个 `TaskRuntime`，并用 `ui://med-autopractice/review-card` 审阅卡向医生呈现提案摘要、依据溯源、回读与截图证据；不支持 MCP 的宿主沿用 `scripts/map_init.py` 与 `scripts/map_runtime.py`。

- **已有任务、草稿或待审医嘱。** 先从原任务存储读回任务和当前版本，呈现待审差异、依据与下一步。结果不确定时先调用 `map_reconcile_task` 查找原提交并独立回读。
- **已有采集包或病历资料。** 使用 `map_structure_record` 或 `scripts/structure_record.py` 保留每项事实的时间、来源和原文；跨病例汇总时导出固定列研究长表。[病历结构化](../../docs/clinical-record.md) · [研究数据集](../../docs/research-dataset.md)
- **需要本院系统取数或回填。** 按工作流绑定患者与就诊，医学组件基于快照产生带版本的候选提案；未完成中文长文输入资格校验的站点自动保持 `draft_only` 安全模式（生成待审草稿供医生审阅复制，绝不盲填系统）。临床判断和正式签署始终由有资质的医生完成。[任务与恢复契约](../../docs/agent-contract.md)

## 确定性偏移与修饰核验

病历结构化后与入库前，可运行 `python3 scripts/clinical_guard_cli.py verify-spans --note <原文> --items <抽取JSON>` 核验字符偏移（Span Grounding）、“否认/待排/既往/家族史”临床修饰冲突及 ICD-10 编码语法；长 FHIR Bundle 使用 `python3 scripts/clinical_guard_cli.py trim-fhir --bundle <JSON>` 裁剪冗余字段。
