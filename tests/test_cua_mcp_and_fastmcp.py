"""Unit tests for ExternalCuaMcpDriver and official FastMCP dual-mode adapter."""

from __future__ import annotations

from pathlib import Path
import pytest

from med_autopractice.adapters.drivers import DSH_CUA_TOOL_MAP, ExternalCuaMcpDriver
from med_autopractice.adapters.playbook_runner import HumanInterruptError
from med_autopractice.adapters.ui import UIStateError
from med_autopractice.agent.task_engine import JsonlAuditSink
from med_autopractice.agent.task_store import SyntheticSqliteTaskStore
from med_autopractice.domain.task import SubjectRef
from med_autopractice.mcp_server import REVIEW_UI_URI, build_fastmcp_server
from med_autopractice.runtime import build_synthetic_runtime


def test_external_cua_mcp_driver_patient_verification_and_readback(tmp_path: Path) -> None:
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
    assert driver.locate("病程记录", selector="#note-editor") == "#note-editor"

    subject = SubjectRef(site_id="sysu-demo", patient_id="PAT-9001", encounter_id="ENC-20261204")
    obs = driver.input_text("患者神清，生命体征平稳。", selector="#note-editor", subject=subject)
    assert "PAT-9001" in obs.full_text()

    wrong_subject = SubjectRef(site_id="sysu-demo", patient_id="PAT-OTHER", encounter_id="ENC-20261204")
    with pytest.raises(UIStateError, match="unique patient and encounter"):
        driver.input_text("不应写入", selector="#note-editor", subject=wrong_subject)

    tbl = driver.extract_table(selector="#orders-table")
    assert tbl.headers == ("医嘱", "状态")
    assert tbl.rows[0]["状态"] == "待签"

    shot = Path(driver.screenshot(label="reconcile"))
    assert shot.is_file()


def test_external_cua_mcp_driver_respects_clinician_interrupt() -> None:
    driver = ExternalCuaMcpDriver(lambda _t, _a: {"interrupted": True})
    with pytest.raises(HumanInterruptError):
        driver.observe()


def test_build_fastmcp_server_mounts_all_tools_and_review_resource(tmp_path: Path) -> None:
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
    app = build_fastmcp_server(rt, fastmcp_cls=StubFastMCP)
    assert app is not None
    assert app.name == "med-autopractice"
    assert len(registered_tools) == 10
    assert "map_site_status" in registered_tools
    assert REVIEW_UI_URI in registered_resources

    status_fn = registered_tools["map_site_status"][1]
    res = status_fn()
    assert res["site_configured"] is False
    html = registered_resources[REVIEW_UI_URI]()
    assert "<!doctype html>" in html.lower() or "<html" in html.lower()
