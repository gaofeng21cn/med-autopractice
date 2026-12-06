"""Progressive 4-tier conversational onboarding & live recorder bridge for MAP."""

from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path
import shutil
from typing import Any
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from med_autopractice.adapters.drivers.kvm_driver import (
    KVMBridgeHttpTransport,
    discover_kvm_bridge_profile,
)
from med_autopractice.adapters.ui import UIStateError
from med_autopractice.platform.security import is_windows, verify_private_directory
from med_autopractice.workflows.catalog import LOCAL_WORKFLOWS
from med_autopractice.workflows.site_playbook import SitePlaybook
from med_autopractice.workflows.site_recorder import PlaybookRecorder
from med_autopractice.workflows.site_sync import inspect_and_sync_site_pack

ROOT = Path(__file__).resolve().parents[3]

PATTERN_FILES: dict[str, str] = {
    "win32_cs": "win32_cs_playbook.json",
    "wpf_workstation": "wpf_workstation_playbook.json",
    "legacy_web_portal": "legacy_web_portal_playbook.json",
    "modern_spa_his": "modern_spa_his_playbook.json",
}


def default_config_root(*, env: dict[str, str] | None = None, home: Path | None = None) -> Path:
    environ = os.environ if env is None else env
    override = environ.get("MAP_CONFIG_HOME", "").strip()
    if override:
        p = Path(override).expanduser().resolve()
        if p.is_relative_to(ROOT):
            raise ValueError("MAP_CONFIG_HOME must live outside the source repository")
        return p
    user_home = (home or Path.home()).expanduser().resolve()
    return user_home / ".config/med-auto-practice"


def _write_private_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not is_windows():
        path.parent.chmod(0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    tmp.replace(path)


class MAPOnboardingWizard:
    """User-friendly setup wizard supporting zero-CLI progressive onboarding (Tier 0 -> Tier 3)."""

    def __init__(self, *, config_root: Path | None = None, repo_root: Path = ROOT) -> None:
        self.repo_root = repo_root.resolve()
        self.config_root = (config_root or default_config_root()).expanduser().resolve()
        if self.config_root.is_relative_to(self.repo_root):
            raise ValueError("Onboarding config_root must live outside the MAP repository")

    @property
    def active_pointer_path(self) -> Path:
        return self.config_root / "active-site.json"

    def read_active_site(self) -> dict[str, Any] | None:
        env_site = os.environ.get("MAP_SITE_DIR", "").strip()
        if env_site:
            p = Path(env_site).expanduser().resolve()
            if p.is_dir() and (p / "deployment.json").is_file():
                return {"active_tier": "custom_env", "site_dir": str(p)}
        if not self.active_pointer_path.is_file():
            return None
        try:
            data = json.loads(self.active_pointer_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def inspect_status(self) -> dict[str, Any]:
        active = self.read_active_site()
        kvm_prof = discover_kvm_bridge_profile()
        kvm_ready = False
        kvm_backend = None
        if kvm_prof.is_file():
            try:
                st = KVMBridgeHttpTransport(profile=kvm_prof).status()
                kvm_ready = bool(st.get("connected"))
                kvm_backend = st.get("backend")
            except UIStateError:
                kvm_ready = False

        return {
            "configured": active is not None,
            "active": active,
            "kvm_bridge": {
                "profile_exists": kvm_prof.is_file(),
                "connected": kvm_ready,
                "backend": kvm_backend,
            },
            "onboarding_choices": [
                {
                    "tier": "tier0_draft",
                    "title": "① 零配置纯文本病历整理与写草稿",
                    "description": "不连接医院系统，直接粘贴或传入已有记录生成带出处结构化病历与病程初稿。",
                },
                {
                    "tier": "tier1_sandbox",
                    "title": "② 内置可视化仿真住院医生站演练（推荐首次体验）",
                    "description": "一键建立全合成演练站点并可启动本地浏览器仿真 HIS，完整体验起草、审阅卡批准与系统回读。",
                },
                {
                    "tier": "tier2_hospital",
                    "title": "③ 接入本院测试环境（本机直连或 KVM Bridge）",
                    "description": "在仓库外加密目录生成本院档案，选择 4 类脱敏 UI 骨架并通过人工示范打点生成只读 Playbook。",
                },
            ],
        }

    def init_tier0_draft(self) -> dict[str, Any]:
        workspace = self.config_root / "draft-workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        if not is_windows():
            workspace.chmod(0o700)
        pointer = {
            "active_tier": "tier0_draft",
            "workspace_dir": str(workspace),
            "site_dir": None,
        }
        _write_private_json(self.active_pointer_path, pointer)
        return {
            "ok": True,
            "tier": "tier0_draft",
            "workspace_dir": str(workspace),
            "message": "已就绪（零外部依赖纯文本模式）。现在可直接发送病历文本或调用 map_structure_record 整理资料。",
        }

    def init_tier1_sandbox(self, *, site_dir: Path | None = None) -> dict[str, Any]:
        target = (site_dir or (self.config_root / "sites/demo-sandbox")).expanduser().resolve()
        if target.is_relative_to(self.repo_root):
            raise ValueError("Sandbox site directory must live outside the repository")
        if any((parent / ".git").exists() for parent in (target, *target.parents)):
            raise PermissionError("use a private deployment directory outside Git")
        target.mkdir(parents=True, exist_ok=True)
        if not is_windows():
            target.chmod(0o700)
        verify_private_directory(target, self.repo_root)

        shutil.copyfile(self.repo_root / "examples/synthetic/local_provider.py", target / "provider.py")
        shutil.copyfile(
            self.repo_root / "tests/fixtures/synthetic-history-collection.json",
            target / "history.json",
        )
        profile = json.loads((self.repo_root / "contracts/site-dependencies.json").read_text(encoding="utf-8"))
        profile["profile_id"] = "demo-local"
        for dep in profile["dependencies"]:
            dep.update(
                state="qualified",
                evidence_ref="demo://evidence/" + dep["id"],
                qualification_ref="demo://qualification/" + dep["id"],
            )
        rules: dict[str, Any] = {}
        capabilities: dict[str, Any] = {}
        for key, wf in LOCAL_WORKFLOWS.items():
            rules[key] = {"approved_ref": f"demo://rules/{key}/1"}
            if key in {"write_inpatient_notes", "write_outpatient_notes"}:
                rules[key]["sections"] = ["观察", "评估", "计划"]
                state: str | None = "saved_draft"
            else:
                state = "recorded" if wf.write_dependency else None
            if key in {"track_document_deadlines", "audit_discharge_records"}:
                rules[key].update(required_documents=["演练记录", "演练签收"], deadline_days={"演练记录": 1})
            if key == "build_disease_cohort":
                rules[key]["include"] = {"program": "demo"}
            if key == "manage_followup":
                rules[key]["intervals"] = {"演练复查": 1}
            capabilities[key] = state

        _write_private_json(target / "dependencies.json", profile)
        _write_private_json(
            target / "deployment.json",
            {
                "schema_version": "map-local-deployment.v1",
                "site_id": "demo-local",
                "capabilities": capabilities,
                "rules": rules,
            },
        )
        pointer = {
            "active_tier": "tier1_sandbox",
            "site_id": "demo-local",
            "site_dir": str(target),
        }
        _write_private_json(self.active_pointer_path, pointer)
        return {
            "ok": True,
            "tier": "tier1_sandbox",
            "site_id": "demo-local",
            "site_dir": str(target),
            "sample_patient": {"patient_id": "synthetic-p01", "encounter_id": "synthetic-e01"},
            "message": (
                "已为您一键初始化合成住院站点（demo-local）。可直接对我说："
                "“为演练患者 synthetic-p01 起草今天的住院病程”或运行 `python3 scripts/run_sandbox_his.py --open-browser` 打开可视化靶场。"
            ),
        }

    def init_tier2_hospital(
        self,
        site_id: str,
        *,
        channel: str = "ip_kvm",
        ui_pattern: str = "win32_cs",
        site_dir: Path | None = None,
        llm_route: str = "pseudonymize_outbound",
    ) -> dict[str, Any]:
        clean_id = "".join(c if c.isalnum() or c in "-_" else "-" for c in site_id.strip()).strip("-")
        if not clean_id:
            raise ValueError("site_id must contain alphanumeric characters")
        if channel not in {"ip_kvm", "browser_cdp", "windows_uia"}:
            raise ValueError("channel must be ip_kvm, browser_cdp, or windows_uia")
        if ui_pattern not in PATTERN_FILES:
            raise ValueError(f"ui_pattern must be one of {', '.join(PATTERN_FILES)}")
        if llm_route not in {"local_trusted", "pseudonymize_outbound"}:
            raise ValueError("llm_route must be local_trusted or pseudonymize_outbound")

        target = (site_dir or (self.config_root / "sites" / clean_id)).expanduser().resolve()
        if target.is_relative_to(self.repo_root):
            raise ValueError("Hospital site directory must live strictly outside the MAP repository")
        target.mkdir(parents=True, exist_ok=True)
        playbooks_dir = target / "playbooks"
        playbooks_dir.mkdir(parents=True, exist_ok=True)
        if not is_windows():
            target.chmod(0o700)
            playbooks_dir.chmod(0o700)

        # 1. Copy & customize UI pattern template into private playbooks/
        tpl_path = self.repo_root / "examples/patterns" / PATTERN_FILES[ui_pattern]
        tpl_doc = json.loads(tpl_path.read_text(encoding="utf-8"))
        tpl_doc["site_id"] = clean_id
        playbook_id = str(tpl_doc["playbook_id"])
        _write_private_json(playbooks_dir / f"{playbook_id}.json", tpl_doc)

        # 2. Initialize dependencies.json with read_mode partial_draft_allowed safety
        dep_doc = json.loads((self.repo_root / "contracts/site-dependencies.json").read_text(encoding="utf-8"))
        dep_doc["profile_id"] = clean_id
        transport_label = "ip_kvm" if channel == "ip_kvm" else "computer_use"
        for dep in dep_doc["dependencies"]:
            if dep["id"] in {"clinical_proposal", "clinical_rules"}:
                dep.update(
                    state="qualified",
                    evidence_ref=f"site://{clean_id}/bootstrap/{dep['id']}",
                    qualification_ref=f"site://{clean_id}/bootstrap/{dep['id']}",
                )
            elif dep["id"].startswith("read_") or dep["id"] == "bind_inpatient":
                dep.update(
                    transport=transport_label,
                    state="observed",
                    evidence_ref=f"site://{clean_id}/observed/{dep['id']}",
                )
        _write_private_json(target / "dependencies.json", dep_doc)

        # 3. Initialize survey.json matching the template system IDs
        systems = [
            {"id": sys_id, "role": "inpatient_ehr", "state": "observed"}
            for sys_id in tpl_doc.get("systems", ["his_ui"])
        ]
        _write_private_json(
            target / "survey.json",
            {
                "schema_version": "map-site-survey.v1",
                "profile_id": clean_id,
                "systems": systems,
                "operations": [
                    {
                        "dependency_id": "bind_inpatient",
                        "system_id": systems[0]["id"],
                        "mode": "read",
                        "semantic_action": "bind_inpatient",
                        "state": "observed",
                        "evidence_refs": [f"site://{clean_id}/survey/bind_inpatient"],
                    }
                ],
            },
        )

        # 4. Initialize declarative deployment.json (no custom provider.py needed; safe draft_only default)
        deployment_doc = {
            "schema_version": "map-local-deployment.v1",
            "site_id": clean_id,
            "read_mode": "partial_draft_allowed",
            "driver": {
                "kind": channel,
                "kvm_backend": "kvm_bridge",
                "llm_route": llm_route,
                "outbound_vision_policy": "ocr_only" if llm_route == "pseudonymize_outbound" else "cropped_only",
                "long_text_qualified": False,
            },
            "ui_profile": {
                "product": f"{ui_pattern}-profile",
                "version": "1",
                "role": "clinician",
                "display_size": [1920, 1080] if channel == "ip_kvm" else [1280, 720],
                "qualification_ref": f"site://{clean_id}/ui-bootstrap",
                "write_capabilities": [],
                "long_text_qualified": False,
            },
            "playbooks": {
                "collect": {"write_inpatient_notes": playbook_id},
            },
            "capabilities": {
                "write_inpatient_notes": "saved_draft",
                "collect_history": None,
            },
            "rules": {
                "write_inpatient_notes": {
                    "approved_ref": f"site://{clean_id}/rules/inpatient-notes-v1",
                    "sections": ["观察", "评估", "计划"],
                },
                "collect_history": {"approved_ref": f"site://{clean_id}/rules/history-v1"},
            },
            "evidence_security": {
                "encryption": {"mode": "none"},
                "retention": {"ttl_hours": 72, "apply_on_startup": True},
            },
        }
        _write_private_json(target / "deployment.json", deployment_doc)

        pointer = {
            "active_tier": "tier2_hospital",
            "site_id": clean_id,
            "channel": channel,
            "ui_pattern": ui_pattern,
            "site_dir": str(target),
        }
        _write_private_json(self.active_pointer_path, pointer)
        return {
            "ok": True,
            "tier": "tier2_hospital",
            "site_id": clean_id,
            "site_dir": str(target),
            "channel": channel,
            "ui_pattern": ui_pattern,
            "write_safety_mode": "draft_only (writeback locked until Tier 3 qualification)",
            "next_step": (
                "请在 KVM Bridge 预览台（或测试界面）开启“教学打点录制”并手动点击一次“检验结果”标签页，"
                "然后调用 map_import_recorded_steps 自动生成脱敏 Playbook。"
            ),
        }

    def import_recorded_playbook(
        self,
        *,
        playbook_id: str = "recorded-read-labs",
        title: str = "人工示范校准操作流程",
        source: str = "kvm_bridge",
        site_dir: Path | None = None,
        events: list[dict[str, Any]] | None = None,
        sandbox_events_url: str | None = None,
        sensitive_tokens: Sequence[str] = (),
    ) -> dict[str, Any]:
        resolved_site = self._resolve_target_site_dir(site_dir)
        deploy_cfg = json.loads((resolved_site / "deployment.json").read_text(encoding="utf-8"))
        site_id = str(deploy_cfg["site_id"])

        if source == "inline":
            raw_events = list(events or [])
        elif source == "kvm_bridge":
            raw_events = KVMBridgeHttpTransport().fetch_recorder_events()
        elif source == "sandbox_url":
            if not sandbox_events_url:
                raise ValueError("sandbox_events_url is required when source='sandbox_url'")
            parsed = urlsplit(sandbox_events_url)
            if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
                raise ValueError("sandbox_events_url must point to loopback http://127.0.0.1")
            opener = build_opener(ProxyHandler({}))
            with opener.open(Request(sandbox_events_url), timeout=5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            raw_events = list(payload.get("events") or [])
        else:
            raise ValueError("source must be 'kvm_bridge', 'sandbox_url', or 'inline'")

        if not raw_events:
            raise ValueError("No recorded events found; click through the target UI with recording enabled first.")

        systems = ("his_ui",)
        survey_file = resolved_site / "survey.json"
        if survey_file.is_file():
            s_doc = json.loads(survey_file.read_text(encoding="utf-8"))
            sys_ids = [s["id"] for s in (s_doc.get("systems") or []) if isinstance(s, dict) and s.get("id")]
            if sys_ids:
                systems = tuple(sys_ids)

        recorder = PlaybookRecorder(
            site_id=site_id,
            playbook_id=playbook_id,
            title=title,
            systems=systems,
            sensitive_tokens=sensitive_tokens,
        )
        doc = recorder.build_document(raw_events)
        out_path = resolved_site / "playbooks" / f"{playbook_id}.json"
        _write_private_json(out_path, doc)
        return {
            "ok": True,
            "site_id": site_id,
            "playbook_id": playbook_id,
            "steps_count": len(doc["steps"]),
            "output_path": str(out_path),
            "state": "unverified",
            "phi_scrubbed": True,
        }

    def qualify_site_status(self, *, site_dir: Path | None = None) -> dict[str, Any]:
        resolved_site = self._resolve_target_site_dir(site_dir)
        deploy_cfg = json.loads((resolved_site / "deployment.json").read_text(encoding="utf-8"))
        playbooks_dir = resolved_site / "playbooks"
        books = SitePlaybook.load_directory(playbooks_dir) if playbooks_dir.is_dir() else ()
        sync_report = None
        if (resolved_site / "survey.json").is_file() and (resolved_site / "dependencies.json").is_file():
            sync_report = inspect_and_sync_site_pack(resolved_site, repo_root=self.repo_root, sync_observed=False).to_dict()

        long_text_ok = bool((deploy_cfg.get("ui_profile") or {}).get("long_text_qualified", False))
        return {
            "ok": True,
            "tier": "tier3_qualification_check",
            "site_id": deploy_cfg.get("site_id"),
            "site_dir": str(resolved_site),
            "playbooks_loaded": [b.playbook_id for b in books],
            "long_text_qualified": long_text_ok,
            "effective_write_mode": "verified_draft_write" if long_text_ok else "draft_only",
            "sync_report": sync_report,
            "recommendation": (
                "当前长文输入尚未完成现场资格验收，已自动启用安全降级模式（draft_only）："
                "MAP 会为您生成带完整依据溯源的病程草稿与医嘱建议卡片，供您审阅复制，绝不向院内系统盲填。"
                if not long_text_ok
                else "已完成长文回读校验，支持保存未签署草稿并执行独立回读核对。"
            ),
        }

    def _resolve_target_site_dir(self, explicit: Path | None) -> Path:
        if explicit is not None:
            resolved = explicit.expanduser().resolve()
        else:
            active = self.read_active_site()
            if not active or not active.get("site_dir"):
                raise ValueError("No active site directory configured; run map_setup_wizard init_hospital or init_sandbox first.")
            resolved = Path(str(active["site_dir"])).expanduser().resolve()
        verify_private_directory(resolved, self.repo_root)
        return resolved
