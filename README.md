<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/medautopractice-logo-dark.webp" />
    <source media="(prefers-color-scheme: light)" srcset="assets/branding/medautopractice-logo.webp" />
    <img src="assets/branding/medautopractice-logo.webp" alt="Med Auto Practice 标志" width="132" decoding="async" />
  </picture>
</p>

<p align="center"><a href="./README.en.md">English</a> | <strong>中文</strong></p>

<h1 align="center">Med Auto Practice</h1>

Med Auto Practice（MAP）是面向医生的开源临床工作智能体。查完房，你可以像交代同事一样，请 MAP 写病程、准备医嘱变更、整理结构化病历和专病队列。无需连接院内网络，即可在本地整理文本病历，或体验内置的可视化仿真住院医生站。接入获准系统并完成站点资格验证后，所有拟写入内容都须先由医生审阅确认，再在执行后从原系统独立回读核验。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/medautopractice-overview-dark.webp" />
    <source media="(prefers-color-scheme: light)" srcset="assets/branding/medautopractice-overview.webp" />
    <img src="assets/branding/medautopractice-overview.webp" alt="MAP 从医生提出任务开始，整理临床资料、起草和审阅，再到医院系统录入与结果核验的工作流" width="100%" decoding="async" loading="lazy" />
  </picture>
</p>

## 三层架构与接入方式

| 层级 | 分工 |
| --- | --- |
| **顶层 · 临床工作流与审阅闭环** | 起草病程、提出医嘱新增、调整与停用建议，校验临床事实变化，清洗病历并生成结构化记录和研究长表。写入前生成临床复核卡，执行后重新打开原系统回读对账。 |
| **中间层 · 免代码操作记录与站点适配** | 提供内置的合成住院医生站与 4 类常见临床终端界面模板。人工示范打点后，导入工具自动剥离可识别的患者标识，并将步骤编译为仓库外的声明式 Playbook。 |
| **底层 · 院内直连或院外 KVM** | 在获准的院内工作站通过 Windows UIA、浏览器 CDP 或 FHIR 接入。院内终端暂无法安装软件时，可经获准的院外通道操作屏幕与键鼠，目标机零软件侵入。通用开源底座支持 GLKVM、PiKVM、JetKVM、NanoKVM、TinyPilot 和标准 VNC 虚拟机。 [KVM Bridge](https://github.com/gaofeng21cn/kvm-bridge) |

## 查房之后，工作怎么继续

查房后，你可以把今天的观察、判断和计划交给 MAP。在已获准并通过资格验证的工作环境中，它围绕同一次就诊调阅相关检验、护理记录和既往病历。资料足够就继续，遇到需要判断的变化或会影响结果的缺项，再请你确认。

审阅病程时，你能回看重要事实的时间和来源。审阅医嘱时，你看到的是拟新增、调整、停用的项目及依据。你可以修改或确认拟变更，MAP 按确认的内容办理，再打开原系统核对保存的结果。诊疗决定和正式签署由医生负责。

工作可以分几次完成。回到一批待审医嘱时，MAP 从原任务带回草稿、依据和当前进度。期间有新结果就先核对受影响的内容。录入中断时，先查原系统里已经保存了什么，再决定从哪里继续。

## 直接这样交代工作

> “结合我刚才的查房记录、昨晚的护理记录和最新检查结果，写一份今天的病程。等我看过，把确认的版本存进病历。”

> “按刚才定下的诊疗方案准备医嘱。先给我看要新增、调整和停用的项目，我确认后你去录入，再核对保存的内容。”

> “按已确定的纳入标准整理这个专病队列，汇总每位患者最近一次的检查结果，列出接下来要随访的患者和还要核实的资料。”

## 快速上手

### 1. 对话式渐进向导（OPL 软件中心或 MCP 客户端）

在 OPL 软件中心安装 **Med Auto Practice**，或在 MCP 客户端加载 MAP 服务。打开新对话即可按手头条件开始，向导会按需初始化演练站点或引导测试接入。

> 整理手头的文本病历，标出前后冲突和需要补充的资料。

> 带我体验仿真住院医生站，走一遍查房、写病程和医嘱审阅。

> 用初始化向导带我接入获准的测试系统，先做只读校准。

### 2. 用源码体验仿真住院医生站（仅需 Git 和 Python 3.10+）

仿真站点只使用 Python 标准库。运行向导时选择仿真站点，直接回车即可确认默认选项。

```bash
git clone https://github.com/gaofeng21cn/med-autopractice.git
cd med-autopractice
python3 scripts/map_init.py
python3 scripts/run_sandbox_his.py --open-browser
```

也可用 `python3 scripts/map_init.py --tier sandbox` 跳过交互。在浏览器里可以查看合成病历、检验结果和草稿。想一键跑完模拟批准与独立回读，在另一个终端进入仓库后运行：

```bash
python3 scripts/map_demo.py
```

### 3. 接入测试环境并录制人工示范

在获准的测试环境选定本机 UIA、浏览器 CDP 或 KVM Bridge，先做只读校准。开启教学打点后，在画面上点选示范步骤。用 `map_import_recorded_steps` 或 `scripts/site_recorder.py` 将采集到的事件转换为脱敏 Playbook，保存在仓库外的本机私有配置目录。

用 `scripts/site_qualify.py` 验证站点操作。KVM 长文输入未通过资格验证时，系统自动保持 `draft_only`，只交付可审阅的草稿。 [KVM Bridge](https://github.com/gaofeng21cn/kvm-bridge) · [站点调研与资格验证](docs/site-survey.md)

## 隐私与安全边界

- 公开仓库的病例、就诊和演练数据均为合成数据，例如 `SYNTH-*`。站点配置、Playbook 和加密任务库保存在仓库外的本机私有目录。
- 跨设备操作默认在本地进行 OCR，只把文字与坐标带入模型上下文（`ocr_only`）。该模式阻断原始全屏截图外发。
- 每项拟变更均须由医生按提案摘要和临床事实版本批准。执行后从原系统独立回读，由医生验收。诊疗决定和正式签署由医生完成。

## 文档与贡献

[安装与上手](docs/getting-started.md) · [架构](docs/architecture.md) · [系统接入与二次开发](docs/hospital-adapters.md) · [站点调研与资格验证](docs/site-survey.md)

[实施顺序与验收](docs/roadmap.md) · [文档索引](docs/README.md) · [贡献指南](CONTRIBUTING.md) · [Apache-2.0 许可证](LICENSE)
