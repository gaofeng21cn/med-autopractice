"""Pure-stdlib unit tests for ExternalCuaMcpDriver and official FastMCP dual-mode adapter."""

from __future__ import annotations

from pathlib import Path
import sys
from contextlib import ExitStack
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from med_autopractice.adapters.drivers import DSH_CUA_TOOL_MAP, ExternalCuaMcpDriver  # noqa: E402
from med_autopractice.adapters.playbook_runner import HumanInterruptError  # noqa: E402
from med_autopractice.adapters.ui import UIStateError  # noqa: E402
from med_autopractice.agent.task_engine import JsonlAuditSink  # noqa: E402
from med_autopractice.agent.task_store import SyntheticSqliteTaskStore  # noqa: E402
from med_autopractice.domain.task import SubjectRef  # noqa: E402
from med_autopractice.mcp_server import REVIEW_UI_URI, build_fastmcp_server  # noqa: E402
from med_autopractice.runtime import build_synthetic_runtime  # noqa: E402


class CuaMcpAndFastMcpTests(unittest.TestCase):
    def test_external_cua_mcp_driver_patient_verification_and_readback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            calls: list[tuple[str, dict]] = []

            def fake_caller(tool: str, args: dict) -> dict:
                calls.append((tool, args))
                if tool == DSH_CUA_TOOL_MAP["interrupt_check"]:
                    return {"interrupted": False}
                if tool == DSH_CUA_TOOL_MAP["observe"]:
                    return {
                        "frame_id": "f-101",
                        "text": "住院病历 患者: PAT-9001 就诊号: ENC-20261204 病程记录",
                    }
                if tool == DSH_CUA_TOOL_MAP["locate"]:
                    return {"element_ref": "#note-editor"}
                if tool == DSH_CUA_TOOL_MAP["fill"]:
                    return {"readback": args["value"]}
                if tool == DSH_CUA_TOOL_MAP["table"]:
                    return {"headers": ["医嘱", "状态"], "rows": [{"医嘱": "血常规", "状态": "待签"}]}
                if tool == DSH_CUA_TOOL_MAP["screenshot"]:
                    out = Path(args["destination"])
                    out.write_bytes(b"\x89PNG\r\n\x1a\n")
                    return {"path": str(out)}
                return {"ok": True}

            driver = ExternalCuaMcpDriver(fake_caller, server_profile="dsh-cua", screenshot_dir=tmp_path)
            self.assertEqual(driver.locate("病程记录", selector="#note-editor"), "#note-editor")

            subject = SubjectRef(site_id="sysu-demo", patient_id="PAT-9001", encounter_id="ENC-20261204")
            obs = driver.input_text("患者神清，生命体征平稳。", selector="#note-editor", subject=subject)
            self.assertIn("PAT-9001", obs.full_text())

            wrong_subject = SubjectRef(site_id="sysu-demo", patient_id="PAT-OTHER", encounter_id="ENC-20261204")
            with self.assertRaisesRegex(UIStateError, "unique patient and encounter"):
                driver.input_text("不应写入", selector="#note-editor", subject=wrong_subject)

            tbl = driver.extract_table(selector="#orders-table")
            self.assertEqual(tbl.headers, ("医嘱", "状态"))
            self.assertEqual(tbl.rows[0]["状态"], "待签")

            shot = Path(driver.screenshot(label="reconcile"))
            self.assertTrue(shot.is_file())

    def test_external_cua_mcp_driver_respects_clinician_interrupt(self) -> None:
        driver = ExternalCuaMcpDriver(lambda _t, _a: {"interrupted": True})
        with self.assertRaises(HumanInterruptError):
            driver.observe()

    def test_build_fastmcp_server_mounts_all_tools_and_review_resource(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            tmp_path = Path(tmp)
            registered_tools: dict[str, tuple[str, object]] = {}
            registered_resources: dict[str, object] = {}

            class StubFastMCP:
                def __init__(self, name: str):
                    self.name = name

                def tool(self, *, name: str, description: str = ""):
                    def _decorator(fn):
                        registered_tools[name] = (description, fn)
                        return fn
                    return _decorator

                def resource(self, uri: str):
                    def _decorator(fn):
                        registered_resources[uri] = fn
                        return fn
                    return _decorator

            store_path = tmp_path / "tasks.sqlite"
            rt, _ui = build_synthetic_runtime(
                SyntheticSqliteTaskStore(store_path),
                JsonlAuditSink(store_path.with_suffix(".audit.jsonl")),
            )
            cleanup.callback(rt.close)
            app = build_fastmcp_server(rt, fastmcp_cls=StubFastMCP)
            self.assertIsNotNone(app)
            self.assertEqual(app.name, "med-autopractice")
            self.assertEqual(len(registered_tools), 12)
            self.assertIn("map_setup_wizard", registered_tools)
            self.assertIn("map_import_recorded_steps", registered_tools)
            self.assertIn("map_site_status", registered_tools)
            self.assertIn(REVIEW_UI_URI, registered_resources)

            status_fn = registered_tools["map_site_status"][1]
            res = status_fn()
            self.assertIs(res["site_configured"], False)
            html = registered_resources[REVIEW_UI_URI]()
            self.assertTrue("<!doctype html>" in html.lower() or "<html" in html.lower())


if __name__ == "__main__":
    unittest.main()
