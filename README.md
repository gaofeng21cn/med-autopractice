<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/medautopractice-logo-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/branding/medautopractice-logo.png" />
    <img src="assets/branding/medautopractice-logo.png" alt="Med Auto Practice 标志" width="132" />
  </picture>
</p>

<p align="center"><a href="./README.en.md">English</a> | <strong>中文</strong></p>

<h1 align="center">Med Auto Practice</h1>

Med Auto Practice（MAP）是面向医生的开源临床工作智能体。我们希望医生查完房，能像交代同事一样把写病程、开医嘱这些工作交给 MAP。

MAP 的设计从医生交办的临床目标出发，在医院现有信息系统里推进，从调阅资料到办理经你确认的工作，最后把实际保存的结果带回来。

<p align="center">
  <img src="assets/branding/medautopractice-overview.png" alt="MAP 从医生提出任务开始，整理临床资料、起草和审阅，再到医院系统录入与结果核验的工作流" width="100%" />
</p>

## 查房之后，工作怎么继续

查房后，你可以把今天的观察、判断和计划交给 MAP。它围绕同一次就诊，沿用本院已有的工作环境，调阅与任务相关的检验、护理记录和既往病历。资料足够时直接往前做，遇到需要判断的变化或会影响结果的缺项，再请你确认。

审阅病程时，你能回看重要事实的时间和来源。审阅医嘱时，你看到的是拟新增、调整、停用的项目及依据。你可以修改或确认拟变更，MAP 按确认的内容办理，再打开原系统核对保存的结果。诊疗决定和正式签署由医生负责。

工作可以分几次完成。回到一批待审医嘱时，MAP 从原任务带回草稿、依据和当前进度。期间有新结果就先核对受影响的内容。录入中断时，先查原系统里已经保存了什么，再决定从哪里继续。

## 直接这样交代工作

病程和医嘱是首批院内接入场景。以下是完整工作方式的示例。

> “结合我刚才的查房记录、昨晚的护理记录和最新检查结果，写一份今天的病程。等我看过，把确认的版本存进病历。”

> “按刚才定下的诊疗方案准备医嘱。先给我看要新增、调整和停用的项目，我确认后你去录入，再核对保存的内容。”

后续的专病队列和随访也沿用这个交办方式。

> “按我们科的纳入标准整理这个专病队列，汇总每位患者最近一次的检查结果，列出接下来要随访的患者和还要核实的资料。”

## 开始使用

在 OPL 软件中心安装 **Med Auto Practice**，在对话里说「带我体验仿真住院医生站，走一遍查房、写病程和审阅」。`map_setup_wizard` 会初始化演练站点。源码用户可运行 `python3 scripts/map_init.py --tier sandbox`，再用 `python3 scripts/run_sandbox_his.py --open-browser` 打开零依赖本地靶场。接入获准的测试系统时，公开的 KVM Bridge 支持人工示范打点，MAP 可将事件转成仓库外的脱敏 Playbook。[安装与上手](docs/getting-started.md) · [开发进展](docs/roadmap.md) · [文档索引](docs/README.md)

[医院部署与二次开发](docs/hospital-adapters.md) · [贡献指南](CONTRIBUTING.md) · [Apache-2.0 许可证](LICENSE)
