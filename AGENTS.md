# Med AutoPractice (MAP)

面向临床病历结构化、院内站点适配与离线部署的医学辅助包（`opl.package.v2`）。遵循 **Progress First** 与 **患者隐私零妥协** 原则：

- **严守医疗隐私硬红线（Fail-Closed）**：`src/med_autopractice/medicine/phi_guard.py`（PHI 患者隐私脱敏拦截）、`src/med_autopractice/storage/crypto.py`（本地加密存储 HMAC 鉴权）与 `scripts/public_release_check.py` 严禁削弱。
- **开放兼容与零本地哈希锁**：Schema 默认允许向前兼容扩展字段；本地配置与知识文档归用户维护，不设 `package_content_lock.json` 字节锁阻断本地调试。
- 修改后运行 `pytest` 与 `python3 scripts/public_release_check.py` 验证通过。
