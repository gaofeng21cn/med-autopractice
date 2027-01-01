"""SQLite task snapshots and their audit events commit in one transaction."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import threading
import time

from med_autopractice.domain.task import (
    AuditEvent, ExecutionReceipt, Fact, Proposal, ReviewDecision, Snapshot,
    SourceCoverage, SubjectRef, SystemReadback, Task, TaskPolicy, TaskRequest,
)
from med_autopractice.platform.locking import exclusive_file_lock
from med_autopractice.platform.security import open_private_rw


class ConcurrentTaskUpdate(RuntimeError):
    pass


class InMemoryTaskStore:
    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}
        self.requests: dict[str, str] = {}

    def validate_request(self, request: TaskRequest) -> None:
        pass

    def get(self, task_id: str) -> Task | None:
        return self.tasks.get(task_id)

    def get_by_request(self, request_id: str) -> Task | None:
        task_id = self.requests.get(request_id)
        return self.tasks.get(task_id) if task_id else None

    def list_tasks(
        self, *, status: str | None = None, patient_id: str | None = None, limit: int = 50
    ) -> list[Task]:
        results: list[Task] = []
        for task in reversed(list(self.tasks.values())):
            if status is not None and task.status != status:
                continue
            if patient_id is not None and task.request.subject.patient_id != patient_id:
                continue
            results.append(task)
            if len(results) >= limit:
                break
        return results

    def save(self, task: Task) -> None:
        existing = self.requests.get(task.request.request_id)
        if existing is not None and existing != task.task_id:
            raise ValueError("request_id already belongs to another task")
        task.revision += 1
        self.tasks[task.task_id] = task
        self.requests[task.request.request_id] = task.task_id


def _subject(data: dict) -> SubjectRef:
    return SubjectRef(**data)


def _task_from_json(body: str) -> Task:
    data = json.loads(body)
    request = data["request"]
    request["subject"] = _subject(request["subject"])
    snapshot = data.get("snapshot")
    if snapshot is not None:
        snapshot = Snapshot(
            _subject(snapshot["subject"]), snapshot["revision"],
            tuple(Fact(**fact) for fact in snapshot["facts"]),
            tuple(snapshot["trace_refs"]),
            tuple(SourceCoverage(
                coverage["source_system"], coverage["scope"], coverage["complete"], tuple(coverage.get("gaps", ())),
            ) for coverage in snapshot.get("coverage", [])),
        )
    proposal = data.get("proposal")
    if proposal is not None:
        proposal = Proposal(
            _subject(proposal["subject"]), proposal["capability_id"],
            proposal["payload"], tuple(proposal["cited_fact_ids"]),
            proposal["generator_ref"],
            tuple(proposal["knowledge_refs"]),
            proposal["schema_version"],
        )
    readback = data.get("readback")
    if readback is not None:
        readback = SystemReadback(
            _subject(readback["subject"]), readback["object_ref"],
            readback["proposal_digest"], readback["state"],
            readback["screenshot_ref"], tuple(readback["trace_refs"]),
            readback.get("visible_payload"), readback.get("observed_at"),
            readback.get("resource_version_ref"),
        )
    receipt = data.get("receipt")
    if receipt is not None:
        receipt = ExecutionReceipt(
            receipt["object_ref"], receipt["state"], tuple(receipt["trace_refs"]),
        )
    events = [
        AuditEvent(
            task_id=event["task_id"], sequence=event["sequence"],
            action=event["action"], outcome=event["outcome"],
            at_utc=event["at_utc"], evidence_refs=tuple(event["evidence_refs"]),
            screenshot_ref=event["screenshot_ref"],
            resource_version_ref=event.get("resource_version_ref"),
        )
        for event in data["events"]
    ]
    policy = data["policy"]
    policy["required_scopes"] = tuple(policy.get("required_scopes", ()))
    return Task(
        task_id=data["task_id"], request=TaskRequest(**request),
        policy=TaskPolicy(**policy),
        revision=data["revision"], status=data["status"], snapshot=snapshot,
        proposal=proposal, prepared_digest=data["prepared_digest"],
        receipt=receipt, readback=readback, review_feedback=data["review_feedback"],
        idempotency_key=data["idempotency_key"],
        reviews=[ReviewDecision(**review) for review in data["reviews"]],
        events=events, input_override=data.get("input_override"),
        required_input=tuple(data.get("required_input", ())),
    )


@dataclass
class _ThreadSession:
    connection: sqlite3.Connection
    pid: int
    identity: tuple[int, int] | None

    def __del__(self) -> None:
        # Thread exit drops the session even if sqlite's statement cache has cycles.
        with suppress(sqlite3.Error):
            self.connection.close()


class SqliteTaskStore:
    def __init__(self, path: Path, *, site_id: str | None = None, serialize_operations: bool = False):
        self.site_id = site_id
        self.path = path
        self.serialize_operations = serialize_operations
        self._local: threading.local | None = threading.local()
        try:
            self._initialize(self._connect())
        except BaseException:
            self.close()
            raise

    def _initialize(self, connection: sqlite3.Connection) -> None:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS tasks ("
                "task_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, "
                "revision INTEGER NOT NULL, body TEXT NOT NULL, "
                "status TEXT, patient_id TEXT)"
            )
            existing_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(tasks)")
            }
            if "status" not in existing_columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN status TEXT")
            if "patient_id" not in existing_columns:
                connection.execute("ALTER TABLE tasks ADD COLUMN patient_id TEXT")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS deployment (id INTEGER PRIMARY KEY CHECK (id = 1), "
                "site_id TEXT NOT NULL)"
            )
            site = connection.execute("SELECT site_id FROM deployment WHERE id = 1").fetchone()
            expected = self.site_id or ""
            if site is None:
                if self.site_id and connection.execute("SELECT 1 FROM tasks LIMIT 1").fetchone():
                    raise PermissionError("existing unbound task database")
                connection.execute("INSERT INTO deployment VALUES (1, ?)", (expected,))
            elif site[0] != expected:
                raise PermissionError("task database belongs to another deployment")

            missing_rows = connection.execute(
                "SELECT task_id, body FROM tasks WHERE status IS NULL OR patient_id IS NULL"
            ).fetchall()
            for row_task_id, raw_body in missing_rows:
                parsed = json.loads(raw_body)
                row_status = str(parsed.get("status") or "")
                row_patient = str(((parsed.get("request") or {}).get("subject") or {}).get("patient_id") or "")
                connection.execute(
                    "UPDATE tasks SET status = ?, patient_id = ? WHERE task_id = ?",
                    (row_status, row_patient, row_task_id),
                )

            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_patient_status ON tasks(patient_id, status)"
            )
            connection.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_tasks_terminal_status_immutable "
                "BEFORE UPDATE OF status ON tasks "
                "WHEN OLD.status IN ('accepted', 'cancelled') AND NEW.status IS NOT OLD.status "
                "BEGIN "
                "SELECT RAISE(ABORT, 'cannot transition terminal task status'); "
                "END"
            )

    def _file_identity(self) -> tuple[int, int] | None:
        try:
            st = self.path.stat()
            return (st.st_dev, st.st_ino)
        except OSError:
            return None

    def _connect(self) -> sqlite3.Connection:
        return self._session().connection

    def _session(self) -> _ThreadSession:
        cache = self._local
        if cache is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed SqliteTaskStore")
        current_pid = os.getpid()
        current_ident = self._file_identity()
        cached = getattr(cache, "entry", None)
        if cached is not None:
            if cached.pid == current_pid and current_ident is not None and cached.identity == current_ident:
                try:
                    cached.connection.execute("SELECT 1")
                    return cached
                except sqlite3.ProgrammingError:
                    pass
            del cache.entry
            del cached

        open_private_rw(self.path)
        # Only the owning thread issues queries. Shutdown may release idle
        # sessions on a different thread once active operations are done.
        conn = sqlite3.connect(self.path, timeout=5.0, check_same_thread=False)
        try:
            # The first journal mode switch can return BUSY without waiting for busy_timeout.
            deadline = time.monotonic() + 5.0
            delay = 0.01
            while True:
                try:
                    conn.execute("PRAGMA journal_mode = WAL").fetchone()
                    break
                except sqlite3.OperationalError as exc:
                    remaining = deadline - time.monotonic()
                    if str(exc) != "database is locked" or remaining <= 0:
                        raise
                    time.sleep(min(delay, remaining))
                    delay = min(delay * 2, 0.25)
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA foreign_keys = ON")
        except BaseException:
            conn.close()
            raise
        session = _ThreadSession(conn, current_pid, self._file_identity())
        cache.entry = session
        return session

    def close(self) -> None:
        # In-flight operations pin their session until the transaction ends.
        self._local = None

    @contextmanager
    def operation(self, task_id: str):
        if not self.site_id:
            yield
            return
        # Declarative tasks share a terminal. SQLite CAS still protects each task commit.
        lock_dir = self.path.parent / ".operations"
        name = "site-terminal" if self.serialize_operations else sha256(task_id.encode()).hexdigest()
        with exclusive_file_lock(lock_dir / name):
            yield

    def _read(self, column: str, value: str) -> Task | None:
        query = {
            "task_id": "SELECT body FROM tasks WHERE task_id = ?",
            "request_id": "SELECT body FROM tasks WHERE request_id = ?",
        }[column]
        session = self._session()
        connection = session.connection
        row = connection.execute(query, (value,)).fetchone()
        if row is None:
            return None
        task = _task_from_json(row[0])
        self.validate_request(task.request)
        return task

    def get(self, task_id: str) -> Task | None:
        return self._read("task_id", task_id)

    def get_by_request(self, request_id: str) -> Task | None:
        return self._read("request_id", request_id)

    def list_tasks(
        self, *, status: str | None = None, patient_id: str | None = None, limit: int = 50
    ) -> list[Task]:
        if limit < 1:
            return []
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("(status = ? OR status IS NULL)")
            params.append(status)
        if patient_id is not None:
            clauses.append("(patient_id = ? OR patient_id IS NULL)")
            params.append(patient_id)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        session = self._session()
        connection = session.connection
        results: list[Task] = []
        # Stream with indexed WHERE + ORDER BY rowid DESC and LIMIT batching so
        # callers with a small limit never deserialize the full historical table.
        cursor_rowid: int | None = None
        batch_size = max(limit, 32)
        while len(results) < limit:
            page_clauses = list(clauses)
            page_params = list(params)
            if cursor_rowid is not None:
                page_clauses.append("rowid < ?")
                page_params.append(cursor_rowid)
            page_where = f" WHERE {' AND '.join(page_clauses)}" if page_clauses else ""
            page_params.append(batch_size)
            rows = connection.execute(
                f"SELECT rowid, body FROM tasks{page_where} ORDER BY rowid DESC LIMIT ?",
                page_params,
            ).fetchall()
            if not rows:
                break
            for rowid, body in rows:
                cursor_rowid = int(rowid)
                task = _task_from_json(body)
                self.validate_request(task.request)
                if status is not None and task.status != status:
                    continue
                if patient_id is not None and task.request.subject.patient_id != patient_id:
                    continue
                results.append(task)
                if len(results) >= limit:
                    break
            if len(rows) < batch_size:
                break
        return results

    def validate_request(self, request: TaskRequest) -> None:
        subject = request.subject
        if self.site_id:
            if subject.site_id != self.site_id:
                raise PermissionError("task belongs to another deployment")
            return
        if (
            not subject.site_id.startswith("demo-")
            or not subject.patient_id.startswith("synthetic-")
            or not request.authority_ref.startswith("demo://")
        ):
            raise ValueError("synthetic task store rejects non-demo identities")

    @staticmethod
    def _audit_event_from_json(raw: str) -> AuditEvent:
        event = json.loads(raw)
        return AuditEvent(
            task_id=event["task_id"],
            sequence=event["sequence"],
            action=event["action"],
            outcome=event["outcome"],
            at_utc=event["at_utc"],
            evidence_refs=tuple(event["evidence_refs"]),
            screenshot_ref=event["screenshot_ref"],
            resource_version_ref=event.get("resource_version_ref"),
        )

    @staticmethod
    def _has_audit_outbox(connection: sqlite3.Connection) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_outbox'"
            ).fetchone()
            is not None
        )

    def _ensure_audit_outbox(self, connection: sqlite3.Connection) -> None:
        if not self._has_audit_outbox(connection):
            connection.execute(
                "CREATE TABLE IF NOT EXISTS audit_outbox ("
                "task_id TEXT NOT NULL, sequence INTEGER NOT NULL, "
                "payload TEXT NOT NULL, projected_at TEXT, "
                "PRIMARY KEY (task_id, sequence))"
            )

    @staticmethod
    def _write_task_row(
        connection: sqlite3.Connection, task: Task, next_revision: int, body: str, patient_id: str
    ) -> None:
        if task.revision == 0:
            try:
                connection.execute(
                    "INSERT INTO tasks (task_id, request_id, revision, body, status, patient_id) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (task.task_id, task.request.request_id, next_revision, body, task.status, patient_id),
                )
            except sqlite3.IntegrityError as error:
                raise ConcurrentTaskUpdate("request was created in another process") from error
        else:
            result = connection.execute(
                "UPDATE tasks SET revision = ?, body = ?, status = ?, patient_id = ? "
                "WHERE task_id = ? AND revision = ? "
                "AND (status IS NULL OR status NOT IN ('accepted', 'cancelled') OR status = ?)",
                (
                    next_revision,
                    body,
                    task.status,
                    patient_id,
                    task.task_id,
                    task.revision,
                    task.status,
                ),
            )
            if result.rowcount != 1:
                raise ConcurrentTaskUpdate("task changed in another process")

    def save(self, task: Task) -> None:
        self.validate_request(task.request)
        next_revision = task.revision + 1
        data = asdict(task)
        data["revision"] = next_revision
        body = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        patient_id = task.request.subject.patient_id
        session = self._session()
        connection = session.connection
        try:
            with connection:
                self._write_task_row(connection, task, next_revision, body, patient_id)
        except sqlite3.Error:
            if connection.in_transaction:
                with suppress(sqlite3.Error):
                    connection.rollback()
            raise
        task.revision = next_revision

    def save_with_audit_outbox(self, task: Task, event: AuditEvent) -> None:
        self.validate_request(task.request)
        next_revision = task.revision + 1
        data = asdict(task)
        data["revision"] = next_revision
        body = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        event_payload = json.dumps(asdict(event), ensure_ascii=False, sort_keys=True, allow_nan=False)
        patient_id = task.request.subject.patient_id
        session = self._session()
        connection = session.connection
        try:
            with connection:
                self._ensure_audit_outbox(connection)
                self._write_task_row(connection, task, next_revision, body, patient_id)
                connection.execute(
                    "INSERT OR IGNORE INTO audit_outbox (task_id, sequence, payload) VALUES (?, ?, ?)",
                    (event.task_id, event.sequence, event_payload),
                )
        except sqlite3.Error:
            if connection.in_transaction:
                with suppress(sqlite3.Error):
                    connection.rollback()
            raise
        task.revision = next_revision

    def pending_audit_events(self, task_id: str | None = None) -> list[AuditEvent]:
        connection = self._session().connection
        if not self._has_audit_outbox(connection):
            return []
        if task_id is not None:
            rows = connection.execute(
                "SELECT payload FROM audit_outbox "
                "WHERE task_id = ? AND projected_at IS NULL ORDER BY sequence ASC",
                (task_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT payload FROM audit_outbox "
                "WHERE projected_at IS NULL ORDER BY task_id ASC, sequence ASC"
            ).fetchall()
        return [self._audit_event_from_json(row[0]) for row in rows]

    def mark_audit_projected(self, task_id: str, sequence: int) -> None:
        connection = self._session().connection
        if not self._has_audit_outbox(connection):
            return
        stamp = datetime.now(timezone.utc).isoformat()
        with connection:
            connection.execute(
                "UPDATE audit_outbox SET projected_at = ? "
                "WHERE task_id = ? AND sequence = ? AND projected_at IS NULL",
                (stamp, task_id, sequence),
            )


class SyntheticSqliteTaskStore(SqliteTaskStore):
    """Preserve the isolated synthetic CLI and existing database format."""

    def __init__(self, path: Path):
        super().__init__(path)
