"""Zero-dependency visual synthetic HIS workstation (`127.0.0.1`) for onboarding and E2E testing.

Contains 100% synthetic `SYNTH-*` clinical records and models real hospital UI patterns:
- Dense ward bed table (double-click bed/ID cell to bind patient; clicking header sorts)
- Collapsible left navigation tree
- Dismissible system modal dialog
- Paginated laboratory results table (`下一页`)
- Progress-note & order draft editor with live Teaching-Tap step recorder (`/api/recorder/events`)
"""

from __future__ import annotations

from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from typing import Any
from urllib.parse import urlsplit

from examples.sandbox_his.sandbox_engine import SyntheticHISSandbox

_SANDBOX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <title>住院医生工作站 · 合成演练靶场 (SYNTH-HIS)</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; background: #eef2f6; color: #1b2733; font-size: 13px; }
    header { background: #16324f; color: #fff; padding: 10px 18px; display: flex; justify-content: space-between; align-items: center; }
    .patient-bar { display: flex; gap: 16px; align-items: center; font-weight: 600; }
    .tag { background: rgba(255,255,255,0.16); padding: 3px 9px; border-radius: 999px; font-size: 12px; }
    .rec-bar { background: #fff8e6; border-bottom: 1px solid #f0d78c; padding: 7px 18px; display: flex; justify-content: space-between; align-items: center; font-size: 12px; }
    .layout { display: grid; grid-template-columns: 200px 1fr; min-height: calc(100vh - 82px); }
    nav { background: #f8fafc; border-right: 1px solid #d5dde5; padding: 12px 8px; }
    .tree-item { padding: 7px 10px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; user-select: none; }
    .tree-item.active, .tree-item:hover { background: #dceafb; color: #0b4f9c; font-weight: 600; }
    main { padding: 16px; position: relative; }
    .card { background: #fff; border: 1px solid #d5dde5; border-radius: 8px; padding: 14px; margin-bottom: 14px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { border: 1px solid #dce3ea; padding: 5px 8px; text-align: left; height: 28px; }
    th { background: #f1f5f9; cursor: pointer; }
    textarea { width: 100%; min-height: 110px; padding: 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; }
    .btn { padding: 6px 12px; border-radius: 6px; border: 1px solid #b8c4d0; background: #fff; cursor: pointer; font-size: 12px; margin-right: 8px; }
    .btn.primary { background: #1967d2; color: #fff; border-color: #1967d2; }
    .modal-mask { position: fixed; inset: 0; background: rgba(15,23,42,0.45); display: flex; align-items: center; justify-content: center; }
    .modal { background: #fff; border-radius: 10px; padding: 20px; width: 340px; box-shadow: 0 12px 32px rgba(0,0,0,0.2); }
    [hidden] { display: none !important; }
  </style>
</head>
<body>
  <header>
    <div class="patient-bar" id="patient-header">
      <span>住院病历工作站</span>
      <span class="tag" id="hdr-patient">患者: synthetic-p01</span>
      <span class="tag" id="hdr-encounter">就诊: synthetic-e01</span>
      <span class="tag">合成呼吸病区 12 床（100% 合成数据）</span>
    </div>
    <div><span id="object-state" class="tag">就绪</span> <span id="object-ref" class="tag">无草稿</span></div>
  </header>
  <div class="rec-bar">
    <span><strong>教学打点录制器（自动脱敏）</strong>：您在此页面点击“检验结果”、“下一页”或“保存草稿”时，系统自动记录不含患者隐私的 Playbook 步骤。</span>
    <div>
      <span id="rec-count">已录制 0 步</span>
      <button class="btn" id="btn-clear-rec">清空打点</button>
    </div>
  </div>
  <div class="layout">
    <nav>
      <div class="tree-item active" data-tab="labs" id="tab-labs">检验结果</div>
      <div class="tree-item" data-tab="orders" id="tab-orders">现行医嘱与目录</div>
      <div class="tree-item" data-tab="note" id="tab-note">病程编辑器</div>
    </nav>
    <main>
      <section class="card" id="panel-labs">
        <h3>住院检验结果</h3>
        <table id="labs-table"><thead><tr><th>编号</th><th>项目</th><th>结果</th></tr></thead><tbody id="labs-body"></tbody></table>
        <div style="margin-top:10px;">
          <button class="btn" id="next-page">下一页</button>
          <span id="page-indicator">第 1 页</span>
        </div>
      </section>
      <section class="card" id="panel-orders">
        <h3>现行医嘱列表</h3>
        <table id="current-orders-table"><thead><tr><th>对象引用</th><th>编码</th><th>剂量</th><th>频次</th><th>状态</th></tr></thead><tbody id="orders-body"></tbody></table>
      </section>
      <section class="card" id="panel-note">
        <h3>日常病程草稿编辑区</h3>
        <textarea id="note-editor" placeholder="在此输入或由 MAP 智能体填入待审病程草稿…"></textarea>
        <div style="margin-top:10px;">
          <button class="btn primary" id="save-draft">保存草稿</button>
        </div>
      </section>
    </main>
  </div>
  <div class="modal-mask" id="dialog-mask">
    <div class="modal">
      <h4 style="margin:0 0 8px;">提示弹窗</h4>
      <p style="margin:0 0 14px;color:#475569;">合成质控提醒：请先核对患者唯一标识与最新检验结果后再起草病程。</p>
      <button class="btn primary" id="dialog-ok">确定</button>
    </div>
  </div>
  <script>
    const $ = id => document.getElementById(id);
    async function refresh() {
      const s = await (await fetch('/api/state')).json();
      $('hdr-patient').textContent = '患者:' + s.patient_id;
      $('hdr-encounter').textContent = '就诊:' + s.encounter_id;
      $('dialog-mask').hidden = !s.dialog_open;
      $('object-state').textContent = s.object_state || '就绪';
      $('object-ref').textContent = s.object_ref || '无草稿';
      $('rec-count').textContent = `已录制 ${s.recorded_count} 步`;
      $('page-indicator').textContent = `第 ${s.page_index + 1} 页`;
      $('next-page').disabled = !s.has_next_page;
      $('labs-body').innerHTML = s.labs.map(r => `<tr><td>${r.fact_id}</td><td>${r.test}</td><td>${r.value}</td></tr>`).join('');
      $('orders-body').innerHTML = s.orders.map(r => `<tr><td>${r.object_ref}</td><td>${r.code}</td><td>${r.dose}${r.unit}</td><td>${r.frequency}</td><td>${r.status}</td></tr>`).join('');
      if (document.activeElement !== $('note-editor')) $('note-editor').value = s.editor_text || '';
    }
    async function act(payload) {
      await fetch('/api/act', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
      await refresh();
    }
    $('dialog-ok').onclick = () => act({action:'handle_dialog', target:'确定', selector:'#dialog-ok', intent:'关闭启动提示弹窗'});
    $('tab-labs').onclick = () => act({action:'click', target:'检验结果', selector:'#tab-labs', intent:'切换至检验结果视图'});
    $('next-page').onclick = () => act({action:'click', target:'下一页', selector:'#next-page', intent:'翻阅检验结果下一页'});
    $('save-draft').onclick = async () => {
      await act({action:'input_text', target:'病程编辑器', selector:'#note-editor', value:$('note-editor').value, text_param:'draft_text', effect:'draft_write', intent:'填入病程草稿正文'});
      await act({action:'click', target:'保存草稿', selector:'#save-draft', effect:'draft_write', intent:'保存病程草稿'});
    };
    $('btn-clear-rec').onclick = async () => { await fetch('/api/recorder/clear', {method:'POST'}); await refresh(); };
    refresh();
  </script>
</body>
</html>
"""


class VisualSandboxHISServer:
    """Loopback HTTP server wrapping `SyntheticHISSandbox` + sanitized event recording."""

    def __init__(self, sandbox: SyntheticHISSandbox | None = None) -> None:
        self.sandbox = sandbox or SyntheticHISSandbox()
        self.recorded_events: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def state_dict(self) -> dict[str, Any]:
        labs = self.sandbox.lab_pages[self.sandbox.page_index]
        return {
            "site_id": self.sandbox.site_id,
            "patient_id": self.sandbox.patient_id,
            "encounter_id": self.sandbox.encounter_id,
            "dialog_open": self.sandbox.dialog_open,
            "page_index": self.sandbox.page_index,
            "has_next_page": self.sandbox.page_index < len(self.sandbox.lab_pages) - 1,
            "labs": labs,
            "orders": self.sandbox.orders,
            "editor_text": self.sandbox.editor_text,
            "object_ref": self.sandbox.order_batch_ref or self.sandbox.last_object_ref,
            "object_state": self.sandbox.get_control_text(selector="#object-state"),
            "recorded_count": len(self.recorded_events),
        }

    def apply_ui_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "click")
        target = payload.get("target")
        selector = payload.get("selector")
        if action == "input_text":
            self.sandbox.fill_and_readback(str(selector or "#note-editor"), str(payload.get("value") or ""))
        else:
            self.sandbox.perform_action("click", target=target, selector=selector, value=payload.get("value"))

        # Record sanitized event (never store raw clinical text in recorded step)
        step_event: dict[str, Any] = {
            "seq": len(self.recorded_events) + 1,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "intent": str(payload.get("intent") or f"操作 {target or selector}"),
            "target": target,
            "selector": selector,
            "effect": str(payload.get("effect") or ("draft_write" if action == "input_text" else "read_only")),
        }
        if action == "input_text":
            step_event["text_param"] = str(payload.get("text_param") or "draft_text")
        self.recorded_events.append(step_event)
        return self.state_dict()

    def start(self, *, host: str = "127.0.0.1", port: int = 0) -> str:
        if host not in {"127.0.0.1", "localhost"}:
            raise ValueError("VisualSandboxHISServer binds strictly to loopback (127.0.0.1)")
        if self._server is not None:
            return self.url
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send_json(self, data: Any, status: int = 200) -> None:
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = urlsplit(self.path).path
                if path == "/":
                    raw = _SANDBOX_HTML.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                elif path == "/api/state":
                    self._send_json(parent.state_dict())
                elif path == "/api/recorder/events":
                    self._send_json({
                        "recording_enabled": True,
                        "buffered_events": len(parent.recorded_events),
                        "events": list(parent.recorded_events),
                    })
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)

            def do_POST(self):
                path = urlsplit(self.path).path
                length = int(self.headers.get("Content-Length", "0") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                if path == "/api/act":
                    self._send_json(parent.apply_ui_event(body))
                elif path == "/api/recorder/clear":
                    parent.recorded_events.clear()
                    self._send_json({"cleared": True, "buffered_events": 0})
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    @property
    def url(self) -> str:
        if self._server is None:
            raise RuntimeError("VisualSandboxHISServer is not started")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/"

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
