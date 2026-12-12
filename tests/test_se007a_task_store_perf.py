"""Regression tests for SE-007a: SQLite connection reuse, WAL PRAGMAs, and indexed list_tasks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import unittest

from med_autopractice.agent.task_store import SqliteTaskStore, SyntheticSqliteTaskStore
from med_autopractice.domain.task import SubjectRef, Task, TaskPolicy, TaskRequest
from med_autopractice.workflows.metrics import compute_site_metrics


def _make_task(idx: int, *, status: str = "ready_to_submit", patient_id: str = "synthetic-p1") -> Task:
    subject = SubjectRef("demo-site", patient_id, f"enc-{idx}")
    req = TaskRequest(
        request_id=f"req-{idx}",
        capability_id="write_inpatient_notes",
        intent="Draft synthetic note",
        subject=subject,
        authority_ref="demo://clinician",
    )
    policy = TaskPolicy("write_inpatient_notes", False, "saved_draft")
    return Task(
        task_id=f"task-{idx:04d}",
        request=req,
        policy=policy,
        revision=0,
        status=status,
        snapshot=None,
        proposal=None,
        prepared_digest=None,
        receipt=None,
        readback=None,
        review_feedback=None,
        idempotency_key=None,
        reviews=[],
        events=[],
    )


class Se007aTaskStorePerfTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "tasks.sqlite"

    def test_wal_pragmas_and_thread_local_connection_reuse(self) -> None:
        store = SyntheticSqliteTaskStore(self.db_path)
        self.addCleanup(store.close)
        c1 = store._connect()
        c2 = store._connect()
        self.assertIs(c1, c2)
        journal_mode = str(c1.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        synchronous = int(c1.execute("PRAGMA synchronous").fetchone()[0])
        busy_timeout = int(c1.execute("PRAGMA busy_timeout").fetchone()[0])
        foreign_keys = int(c1.execute("PRAGMA foreign_keys").fetchone()[0])
        self.assertEqual(journal_mode, "wal")
        self.assertEqual(synchronous, 1)  # NORMAL
        self.assertEqual(busy_timeout, 5000)
        self.assertEqual(foreign_keys, 1)

    def test_legacy_table_migration_backfills_columns_and_pushes_down_filters(self) -> None:
        # Simulate pre-SE-007a schema without status / patient_id columns.
        raw = sqlite3.connect(self.db_path)
        try:
            raw.execute(
                "CREATE TABLE tasks ("
                "task_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, "
                "revision INTEGER NOT NULL, body TEXT NOT NULL)"
            )
            raw.execute("CREATE TABLE deployment (id INTEGER PRIMARY KEY CHECK (id = 1), site_id TEXT NOT NULL)")
            raw.execute("INSERT INTO deployment VALUES (1, '')")
            raw.commit()
        finally:
            raw.close()

        seed_store = SyntheticSqliteTaskStore(self.db_path)
        t1 = _make_task(1, status="accepted", patient_id="synthetic-alpha")
        t2 = _make_task(2, status="draft_only", patient_id="synthetic-beta")
        t3 = _make_task(3, status="accepted", patient_id="synthetic-beta")
        for task in (t1, t2, t3):
            seed_store.save(task)
        seed_store.close()

        # Null out indexed columns on t1 to verify startup backfill + corrupt non-matching row skip.
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("UPDATE tasks SET status = NULL, patient_id = NULL WHERE task_id = ?", (t1.task_id,))
            conn.execute(
                "INSERT INTO tasks (task_id, request_id, revision, body, status, patient_id) "
                "VALUES ('corrupt-unmatched', 'req-corrupt', 1, '{not-valid-json', 'cancelled', 'synthetic-other')"
            )
            conn.commit()
        finally:
            conn.close()

        reopened = SyntheticSqliteTaskStore(self.db_path)
        self.addCleanup(reopened.close)
        # Filtering by status='accepted' uses SQL WHERE pushdown and never parses the 'cancelled' row.
        accepted = reopened.list_tasks(status="accepted", limit=10)
        self.assertEqual([item.task_id for item in accepted], ["task-0003", "task-0001"])

        beta_only = reopened.list_tasks(status="accepted", patient_id="synthetic-beta", limit=1)
        self.assertEqual([item.task_id for item in beta_only], ["task-0003"])

    def test_concurrent_reads_and_metrics_with_busy_timeout(self) -> None:
        store = SqliteTaskStore(self.db_path, site_id="site-a")
        self.addCleanup(store.close)
        for i in range(12):
            subject = SubjectRef("site-a", f"p-{i % 3}", f"enc-{i}")
            req = TaskRequest(f"r-{i}", "write_inpatient_notes", "note", subject, "auth://doc")
            pol = TaskPolicy("write_inpatient_notes", False, "saved_draft")
            task = Task(
                task_id=f"t-{i:03d}", request=req, policy=pol, revision=0,
                status="accepted" if i % 2 == 0 else "draft_only",
                snapshot=None, proposal=None, prepared_digest=None,
                receipt=None, readback=None, review_feedback=None,
                idempotency_key=None, reviews=[], events=[],
            )
            store.save(task)

        def worker(idx: int) -> int:
            items = store.list_tasks(status="accepted", limit=3)
            metrics = compute_site_metrics(self.db_path)
            return len(items) + int(metrics["total_tasks"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            totals = list(pool.map(worker, range(8)))
        self.assertEqual(totals, [15] * 8)


if __name__ == "__main__":
    unittest.main()
