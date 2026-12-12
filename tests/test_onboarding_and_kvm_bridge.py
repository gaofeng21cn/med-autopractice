"""End-to-end tests for progressive onboarding wizard, visual sandbox HIS, and kvm-bridge HTTP transport."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from contextlib import ExitStack
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from examples.sandbox_his.web_app import VisualSandboxHISServer  # noqa: E402
from med_autopractice.adapters.drivers.kvm_driver import (  # noqa: E402
    KVMBridgeHttpTransport,
    KVMUIDriver,
)
from med_autopractice.adapters.playbook_runner import HumanInterruptError  # noqa: E402
from med_autopractice.agent.task_engine import JsonlAuditSink  # noqa: E402
from med_autopractice.agent.task_store import SyntheticSqliteTaskStore  # noqa: E402
from med_autopractice.mcp_server import MAPMCPServer  # noqa: E402
from med_autopractice.runtime import build_synthetic_runtime  # noqa: E402
from med_autopractice.workflows.onboarding import MAPOnboardingWizard  # noqa: E402


class OnboardingAndSandboxTests(unittest.TestCase):
    def test_four_tier_onboarding_and_visual_sandbox_recording_bridge(self) -> None:
        with tempfile.TemporaryDirectory(prefix="map-onboard-") as tmp:
            cfg_root = Path(tmp) / "map-config"
            wizard = MAPOnboardingWizard(config_root=cfg_root, repo_root=ROOT)

            st0 = wizard.inspect_status()
            self.assertFalse(st0["configured"])
            self.assertEqual(len(st0["onboarding_choices"]), 3)

            # Tier 0
            t0 = wizard.init_tier0_draft()
            self.assertTrue(t0["ok"])
            self.assertTrue(Path(t0["workspace_dir"]).is_dir())

            # Tier 2 hospital site initialization + safe draft_only default
            t2 = wizard.init_tier2_hospital("ward-alpha", channel="ip_kvm", ui_pattern="win32_cs")
            self.assertTrue(t2["ok"])
            site_dir = Path(t2["site_dir"])
            self.assertTrue((site_dir / "deployment.json").is_file())
            self.assertTrue((site_dir / "dependencies.json").is_file())

            # Launch loopback VisualSandboxHISServer, perform UI actions, and import recorded playbook!
            sandbox_srv = VisualSandboxHISServer()
            url = sandbox_srv.start(port=0)
            try:
                sandbox_srv.apply_ui_event({
                    "action": "handle_dialog",
                    "target": "确定",
                    "selector": "#dialog-ok",
                    "intent": "关闭提示患者:张三 13800138000",
                })
                sandbox_srv.apply_ui_event({
                    "action": "click",
                    "target": "检验结果",
                    "selector": "#tab-labs",
                    "intent": "打开检验结果",
                })
                sandbox_srv.apply_ui_event({
                    "action": "input_text",
                    "target": "病程编辑器",
                    "selector": "#note-editor",
                    "value": "患者张三今日查房神清，血压平稳。",
                    "intent": "填写患者:张三病程",
                })

                imported = wizard.import_recorded_playbook(
                    playbook_id="recorded-ward-flow",
                    source="sandbox_url",
                    site_dir=site_dir,
                    sandbox_events_url=url.rstrip("/") + "/api/recorder/events",
                    sensitive_tokens=("张三",),
                )
                self.assertTrue(imported["ok"])
                pb_file = Path(imported["output_path"])
                pb_text = pb_file.read_text(encoding="utf-8")
                self.assertNotIn("张三", pb_text)
                self.assertNotIn("13800138000", pb_text)
                self.assertNotIn("血压平稳", pb_text)
                self.assertIn("verify_subject_before_workflow", pb_text)

                qual = wizard.qualify_site_status(site_dir=site_dir)
                self.assertEqual(qual["effective_write_mode"], "draft_only")
                self.assertIn("recorded-ward-flow", qual["playbooks_loaded"])
            finally:
                sandbox_srv.stop()

    def test_mcp_setup_wizard_hot_switches_to_sandbox_and_runs_task(self) -> None:
        with tempfile.TemporaryDirectory(prefix="map-mcp-wiz-") as tmp, ExitStack() as cleanup:
            tmp_path = Path(tmp)
            store_path = tmp_path / "initial.sqlite"
            rt, _ = build_synthetic_runtime(
                SyntheticSqliteTaskStore(store_path),
                JsonlAuditSink(store_path.with_suffix(".audit.jsonl")),
            )
            mcp = MAPMCPServer(rt, repo_root=ROOT, config_root=tmp_path / "cfg")
            cleanup.callback(lambda: mcp.runtime.close())

            init_res = mcp.call_tool("map_setup_wizard", {"action": "init_sandbox"})
            self.assertFalse(init_res["isError"], init_res)
            self.assertEqual(init_res["structuredContent"]["site_id"], "demo-local")

            # Immediately start a task on the hot-mounted demo-local site!
            task_res = mcp.call_tool(
                "map_start_task",
                {
                    "request_id": "wiz-note-1",
                    "capability_id": "write_inpatient_notes",
                    "intent": "起草住院日常病程",
                    "site_id": "demo-local",
                    "patient_id": "synthetic-p01",
                    "encounter_id": "synthetic-e01",
                    "authority_ref": "demo://grant",
                },
            )
            self.assertFalse(task_res["isError"], task_res)
            self.assertIn("proposal", task_res["structuredContent"])
            self.assertIn("ui", task_res.get("_meta", {}))

    def test_kvm_bridge_loopback_http_transport_and_ocr_only_policy(self) -> None:
        with tempfile.TemporaryDirectory(prefix="map-kvm-http-") as tmp:
            tmp_path = Path(tmp)
            profile = tmp_path / "device.json"
            profile.write_text('{"backend": "mock"}\n', encoding="utf-8")
            os.chmod(profile, 0o600)

            state = {"mode": "agent", "clicks": [], "obs_include_image": []}

            class FakeGatewayHandler(BaseHTTPRequestHandler):
                def log_message(self, format, *args):
                    return

                def _reply(self, obj: dict, code: int = 200):
                    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

                def do_GET(self):
                    if self.headers.get("Authorization") != "Bearer test-secret":
                        self._reply({"error": "unauthorized"}, 401)
                        return
                    if self.path == "/api/status":
                        self._reply({
                            "connected": True,
                            "backend": "mock",
                            "control_mode": state["mode"],
                            "control_owner": "agent" if state["mode"] == "agent" else "manual",
                            "vision_policy": "ocr_only",
                        })
                    elif self.path.startswith("/api/recorder/events"):
                        self._reply({
                            "recording_enabled": True,
                            "events": [{"seq": 1, "action": "click", "target": "检验结果", "region_hint": [10, 20, 120, 60]}],
                        })

                def do_POST(self):
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                    m = body.get("method")
                    if m == "agent_acquire":
                        self._reply({"acquired": True})
                    elif m == "observe":
                        args = body.get("args") or []
                        inc_img = bool(args[3]) if len(args) > 3 else False
                        state["obs_include_image"].append(inc_img)
                        self._reply({
                            "observation": {
                                "frame_id": "f-mock-1",
                                "captured_at": "2026-12-06T00:00:00Z",
                                "original_size": [1280, 720],
                                "ocr": {
                                    "words": [
                                        {"text": "SYNTH-P01", "confidence": 99, "box": [10, 10, 90, 22]},
                                        {"text": "SYNTH-E01", "confidence": 99, "box": [110, 10, 90, 22]},
                                        {"text": "检验结果", "confidence": 98, "box": [200, 40, 80, 24]},
                                    ]
                                },
                            },
                            "image": None,
                        })
                    elif m == "action":
                        state["clicks"].append(body)
                        self._reply({
                            "observation": {
                                "frame_id": "f-mock-2",
                                "captured_at": "2026-12-06T00:00:01Z",
                                "original_size": [1280, 720],
                                "ocr": {"words": [{"text": "WBC 11.2", "confidence": 97, "box": [40, 120, 100, 20]}]},
                            },
                            "image": None,
                        })
                    else:
                        self._reply({"released": True})

            srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeGatewayHandler)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                port = srv.server_address[1]
                desc = profile.with_suffix(".service.json")
                desc.write_text(json.dumps({"origin": f"http://127.0.0.1:{port}", "token": "test-secret"}), encoding="utf-8")
                os.chmod(desc, 0o600)

                driver = KVMUIDriver.from_config({
                    "kvm_backend": "kvm_bridge",
                    "kvm_profile": str(profile),
                    "llm_route": "pseudonymize_outbound",
                })
                self.assertEqual(driver.outbound_vision_policy, "ocr_only")
                after = driver.act("click", target="检验结果")
                self.assertIn("WBC 11.2", after.full_text())
                self.assertEqual(state["obs_include_image"], [False])
                self.assertEqual(len(state["clicks"]), 1)

                # Verify recorder events pull & CLI kvm_status.py
                events = KVMBridgeHttpTransport(profile=profile).fetch_recorder_events()
                self.assertEqual(events[0]["target"], "检验结果")

                cli_res = subprocess.run(
                    [sys.executable, str(ROOT / "scripts/kvm_status.py"), "--profile", str(profile)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertTrue(json.loads(cli_res.stdout)["gateway_running"])

                # Human takeover immediately raises HumanInterruptError
                state["mode"] = "manual"
                with self.assertRaises(HumanInterruptError):
                    driver.observe()
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
