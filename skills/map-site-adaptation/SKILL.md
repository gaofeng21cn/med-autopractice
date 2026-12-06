---
name: map-site-adaptation
description: MAP 的医院系统适配技能。首次将 MAP 接入本院测试环境、利用 KVM Bridge 教学打点生成脱敏 Playbook、验证原生接口/中间件/界面操作时使用。
---

# 帮医生把一项工作零代码接入本院系统

从医生要取得的具体临床目标出发（例如「先取回当前住院患者的一项检验结果」），优先使用对话式向导与教学打点录制，避免让医生手写 JSON 或代跑繁琐脚本。

## 1. 查看或初始化站点档案

1. 优先调用 MCP 工具 `map_setup_wizard(action="inspect")` 与 `map_site_status`（无 MCP 时运行 `python3 scripts/map_init.py --tier status`）。
2. 若尚未创建本院私有目录，调用 `map_setup_wizard(action="init_hospital", site_id="<代号>", channel="ip_kvm"|"browser_cdp"|"windows_uia", ui_pattern="win32_cs"|"wpf_workstation"|"legacy_web_portal"|"modern_spa_his")`，自动在仓库外 `~/.config/med-auto-practice/sites/<代号>/` 生成全套 `0700` 权限配置骨架与 `draft_only` 安全默认项。
3. 使用隔离终端 IP-KVM 或虚拟机时，通过 `python3 scripts/kvm_status.py` 检查通用底座 `kvm-bridge`（支持 GLKVM、PiKVM、JetKVM、NanoKVM、VNC 与 Mock）的本地回环网关状态与 `vision_policy="ocr_only"` 隐私护栏。

## 2. 人工示范打点生成脱敏 Playbook（免手写步骤）

1. 请医生在 `KVM Bridge` 预览台或原生桌面控制台开启**「教学打点录制」**，在测试患者界面手动点击一次目标导航入口（如“检验结果”、“下一页”）。
2. 调用 MCP 工具 `map_import_recorded_steps(source="kvm_bridge", playbook_id="read-labs")`（或在本地可视化仿真靶场演练时传 `source="sandbox_url"`；CLI 下运行 `python3 scripts/site_recorder.py --from-kvm-bridge --site-id <代号> --playbook-id read-labs --output <私有路径>`）。
3. 录制器会自动补充前置 `verify_subject` 患者双标识核对步骤、将输入内容替换为参数占位符 `text_param` 并剥离身份证/手机号/姓名等敏感标识，落盘为 `unverified` 状态的 `map-site-playbook.v2` JSON。

## 3. 单点资格校验与安全分级开放

1. 调用 `map_setup_wizard(action="qualify")` 或运行 `python3 scripts/site_qualify.py` 检查 Playbook 结构、身份核对、分页与回读证据。
2. **严守安全边界**：未通过中文长文输入与独立回读资格校验前，保持 `long_text_qualified=false`（`draft_only`），只读取资料并生成带依据草稿供医生审阅，绝不自动写入病历或医嘱。医院真实地址、窗口标题、截图证据与患者资料永远保存在仓库外私有目录，绝不进入公开代码库。[公开范围与部署边界](../../docs/public-scope.md)
