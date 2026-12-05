"""External MCP / Computer-Use Agent (CUA) Delegated Driver for MAP.

Decouples clinical EHR/HIS screen workflows from OS-specific hardware packages by
routing observations, actions, readback-verified text entry, and screenshots through
any standard MCP/CUA host surface (e.g. `dsh-cua`, `cua-driver`, `glkvm-native`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from med_autopractice.adapters.playbook_runner import (
    HumanInterruptError,
    ScreenObservation,
    TableData,
)
from med_autopractice.adapters.ui import UIStateError
from med_autopractice.domain.task import SubjectRef

CuaMcpToolCaller = Callable[[str, dict[str, Any]], dict[str, Any]]

DEFAULT_TOOL_MAP: dict[str, str] = {
    "observe": "cua_observe",
    "locate": "cua_locate",
    "act": "cua_act",
    "fill": "cua_fill",
    "table": "cua_extract_table",
    "screenshot": "cua_screenshot",
    "interrupt_check": "cua_interrupt_status",
}

DSH_CUA_TOOL_MAP: dict[str, str] = {
    "observe": "dsh_cua_observe",
    "locate": "dsh_cua_locate",
    "act": "dsh_cua_act",
    "fill": "dsh_cua_type_and_readback",
    "table": "dsh_cua_read_table",
    "screenshot": "dsh_cua_screenshot",
    "interrupt_check": "dsh_cua_interrupt_status",
}


class ExternalCuaMcpDriver:
    """UIDriver delegating UI interaction to an external MCP/CUA server."""

    def __init__(
        self,
        call_tool: CuaMcpToolCaller,
        *,
        server_profile: str = "generic",
        tool_map: dict[str, str] | None = None,
        screenshot_dir: Path | None = None,
    ):
        self._call_tool = call_tool
        self.server_profile = server_profile
        base_map = DSH_CUA_TOOL_MAP if server_profile == "dsh-cua" else DEFAULT_TOOL_MAP
        self._tool_map = {**base_map, **(tool_map or {})}
        self.screenshot_dir = screenshot_dir

    def _invoke(self, op: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool_name = self._tool_map[op]
        result = self._call_tool(tool_name, arguments)
        if not isinstance(result, dict):
            raise UIStateError(f"CUA MCP tool {tool_name!r} returned non-object payload")
        if result.get("isError") is True:
            raise UIStateError(f"CUA MCP tool {tool_name!r} failed: {result.get('error') or result.get('content')}")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        content = result.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict) and first.get("type") == "text" and isinstance(first.get("text"), str):
                try:
                    parsed = json.loads(first["text"])
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    pass
        return result

    def check_human_interrupt(self) -> None:
        status = self._invoke("interrupt_check", {})
        if status.get("interrupted") is True:
            raise HumanInterruptError("clinician input detected by external CUA host")

    def _observe_unchecked(self, region: tuple[int, int, int, int] | None = None) -> ScreenObservation:
        payload = self._invoke("observe", {"region": list(region)} if region else {})
        return ScreenObservation(
            frame_id=str(payload.get("frame_id") or f"cua-{uuid4().hex[:8]}"),
            text=str(payload.get("text") or ""),
            captured_at=str(payload.get("captured_at") or datetime.now(timezone.utc).isoformat()),
            metadata=dict(payload.get("metadata") or {"driver": "cua_mcp", "profile": self.server_profile}),
        )

    def observe(self, region: tuple[int, int, int, int] | None = None) -> ScreenObservation:
        self.check_human_interrupt()
        return self._observe_unchecked(region=region)

    def read_field(
        self,
        *,
        target: str | None = None,
        selector: str | None = None,
        region_hint: tuple[int, int, int, int] | None = None,
    ) -> ScreenObservation:
        self.check_human_interrupt()
        payload = self._invoke(
            "observe",
            {
                k: v
                for k, v in {
                    "target": target,
                    "selector": selector,
                    "region": list(region_hint) if region_hint else None,
                }.items()
                if v is not None
            },
        )
        return ScreenObservation(
            frame_id=str(payload.get("frame_id") or f"cua-{uuid4().hex[:8]}"),
            text=str(payload.get("text") or ""),
            captured_at=str(payload.get("captured_at") or datetime.now(timezone.utc).isoformat()),
            metadata=dict(payload.get("metadata") or {"driver": "cua_mcp"}),
        )

    def locate(
        self,
        target: str | None,
        *,
        selector: str | None = None,
        region_hint: tuple[int, int, int, int] | None = None,
    ) -> str:
        self.check_human_interrupt()
        payload = self._invoke(
            "locate",
            {
                k: v
                for k, v in {
                    "target": target,
                    "selector": selector,
                    "region": list(region_hint) if region_hint else None,
                }.items()
                if v is not None
            },
        )
        ref = payload.get("element_ref") or payload.get("selector") or selector or target
        if not isinstance(ref, str) or not ref.strip():
            raise UIStateError(f"external CUA could not locate target: {selector or target!r}")
        return ref

    def act(
        self,
        kind: str,
        *,
        target: str | None = None,
        selector: str | None = None,
        region_hint: tuple[int, int, int, int] | None = None,
        value: Any = None,
    ) -> ScreenObservation:
        self.check_human_interrupt()
        self._invoke(
            "act",
            {
                k: v
                for k, v in {
                    "kind": kind,
                    "target": target,
                    "selector": selector,
                    "region": list(region_hint) if region_hint else None,
                    "value": value,
                }.items()
                if v is not None
            },
        )
        return self._observe_unchecked(region=region_hint)

    def input_text(
        self,
        text: str,
        *,
        target: str | None = None,
        selector: str | None = None,
        region_hint: tuple[int, int, int, int] | None = None,
        subject: SubjectRef | None = None,
    ) -> ScreenObservation:
        self.check_human_interrupt()
        if subject is not None:
            obs = self._observe_unchecked(region=region_hint)
            blob = obs.full_text()
            if subject.patient_id not in blob or subject.encounter_id not in blob:
                raise UIStateError("unique patient and encounter identifiers are not both visible")
        sel = selector or (target if target else "")
        if not sel:
            raise UIStateError("CUA input_text requires a target or selector")
        payload = self._invoke(
            "fill",
            {
                "selector": sel,
                "value": text,
                **({"region": list(region_hint)} if region_hint else {}),
            },
        )
        readback = payload.get("readback")
        if readback != text:
            raise UIStateError("external CUA readback differs from entered clinical text")
        return self._observe_unchecked(region=region_hint)

    def extract_table(
        self,
        *,
        target: str | None = None,
        selector: str | None = None,
        region_hint: tuple[int, int, int, int] | None = None,
    ) -> TableData:
        self.check_human_interrupt()
        payload = self._invoke(
            "table",
            {
                "selector": selector or target or "table",
                **({"region": list(region_hint)} if region_hint else {}),
            },
        )
        raw_headers = payload.get("headers") or ()
        raw_rows = payload.get("rows") or ()
        return TableData(
            headers=tuple(str(h) for h in raw_headers),
            rows=tuple(dict(r) for r in raw_rows if isinstance(r, dict)),
            has_next=bool(payload.get("has_next", False)),
        )

    def screenshot(
        self, *, region: tuple[int, int, int, int] | None = None, label: str | None = None
    ) -> str:
        self.check_human_interrupt()
        directory = self.screenshot_dir or Path.cwd()
        directory.mkdir(parents=True, exist_ok=True)
        safe_label = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (label or "shot"))
        dest = directory / f"cua-{safe_label}-{uuid4().hex[:8]}.png"
        payload = self._invoke(
            "screenshot",
            {
                "destination": str(dest),
                **({"region": list(region)} if region else {}),
            },
        )
        return str(payload.get("path") or dest)
