# 快速上手

在 OPL 软件中心安装 **Med Auto Practice**，或运行 `opl pack install med-autopractice --json`。安装后打开新对话即可使用 MAP 主 Skill 和医院系统适配 Skill。

## 用一句话开始

在支持 Package MCP 的对话中说「带我体验仿真住院医生站，走一遍查房、写病程和审阅」。MAP 通过 `map_setup_wizard` 初始化合成站点，再引导你打开本地页面。手头已有病历时，也可以直接说「整理手头病历，标出前后冲突和需要补充的资料」。

源码用户可用 Python 3.10+ 启动相同的向导和可视化靶场：

```sh
python3 scripts/map_init.py --tier sandbox
python3 scripts/run_sandbox_his.py --open-browser
```

仿真住院医生站只使用 Python 标准库，在本机回环地址运行，页面只含合成数据。点开检验结果后，可让 MAP 从页面的教学事件生成 Playbook。需要接入获准的测试系统时，可从本机 UIA/CDP 或 [KVM Bridge](https://github.com/gaofeng21cn/kvm-bridge) 选择通道，开启教学打点，调用 `map_import_recorded_steps` 将示范步骤脱敏为仓库外的 Playbook。

## 运行合成病例

想看一次完整演练，可以说「用 MAP 演示医嘱调整，给我看批准的版本和系统回读」。也可在 macOS、Linux 或 WSL 使用 Git 和 Python 3.10+ 运行同一示例。

```sh
git clone https://github.com/gaofeng21cn/med-autopractice.git
cd med-autopractice
python3 scripts/project_status.py --json
python3 scripts/map_demo.py
```

`map_demo.py` 用临时任务库生成拟变更，记录模拟医生对提案和事实版本的批准，再从模拟系统读回对象供验收。输出中的 `mode` 为 `synthetic`，状态依次为 `needs_pre_submit_review`、`needs_clinician_acceptance`、`accepted`。退出时清理临时任务库。

## 分步体验与恢复

在源码根目录执行以下命令。任务库和审计文件保存在同一临时目录，终端退出后仍可通过该路径查看。

```sh
map_run_dir=$(mktemp -d)
python3 scripts/map_runtime.py start --store "$map_run_dir/tasks.sqlite" \
  --request examples/synthetic/revise-orders.json
```

从输出记录 `task_id`、`proposal.digest` 和 `snapshot.revision`。查看提案内容后，把这三个值分别填入下面的变量。

```sh
map_task_id='<task_id>'
map_proposal_digest='<proposal.digest>'
map_facts_revision='<snapshot.revision>'

python3 scripts/map_runtime.py submit --store "$map_run_dir/tasks.sqlite" \
  --task-id "$map_task_id" --clinician demo-doctor \
  --digest "$map_proposal_digest" --revision "$map_facts_revision"
```

检查 `execution.readback` 中的对象、状态和提案摘要。确认后执行模拟验收。用同一任务库与任务 ID 查询状态，或用同一份请求重复执行 `start` 以恢复任务。

```sh
python3 scripts/map_runtime.py review --store "$map_run_dir/tasks.sqlite" \
  --task-id "$map_task_id" --clinician demo-doctor --accept
python3 scripts/map_runtime.py show --store "$map_run_dir/tasks.sqlite" \
  --task-id "$map_task_id"
```

每份新任务使用独立的 `request_id`。`reconcile` 用于回查提交结果不确定的任务。各状态及证据要求见 [Agent 调用契约](agent-contract.md)。

## 用合成站点演练

在 MAP 内容根运行以下命令，可在临时目录建立合成站点、请求、任务库及模拟目标系统（对应[接入本院环境](site-integration.md#接入本院环境)的同一 `map_runtime.py --site` 入口）：

```sh
map_demo_root=$(mktemp -d)
python3 examples/synthetic/local_deployment.py "$map_demo_root/site"
python3 scripts/map_runtime.py start --site "$map_demo_root/site" \
  --request "$map_demo_root/site/write_inpatient_notes.json"
python3 scripts/map_runtime.py batch --site "$map_demo_root/site" \
  --requests "$map_demo_root/site/batch.json"
```

单项请求返回任务 ID、资料版本、提案摘要与下一动作，只读结果进入 `review_result`。拟写入内容需先由医生按摘要与资料版本批准，再从目标对象独立回读；将上步输出的三个变量值替换后可演练批准与验收：

```sh
python3 scripts/map_runtime.py submit --site "$map_demo_root/site" \
  --task-id "$map_task_id" --clinician demo-clinician \
  --digest "$map_proposal_digest" --revision "$map_facts_revision"
python3 scripts/map_runtime.py review --site "$map_demo_root/site" \
  --task-id "$map_task_id" --clinician demo-clinician \
  --digest "$map_proposal_digest" --accept
```

再次使用相同 `request_id` 会打开原任务；`refresh` 用于更新未提交任务的原始资料，`needs_input` 返回缺失提示后通过 `refresh --inputs <JSON 文件>` 补充；`reconcile` 用于回查结果不确定的写入。

## 按任务继续

| 目标 | 入口 |
| --- | --- |
| 用合成采集包生成结构化病历和研究长表 | [病历结构化示例](../tests/fixtures/README.md) |
| 配置部署依赖、站点调研与本院接入 | [部署档案与运行接入](site-integration.md#接入本院环境) |
| 替换提案生成器或实现系统适配器 | [医院接入与二次开发](hospital-adapters.md#二次开发) |

真实临床执行仍须由各站点完成适配、授权和逐项资格验证，见[实施顺序与验收](roadmap.md)。
