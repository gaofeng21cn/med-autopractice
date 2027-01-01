"""Adapter-independent task lifecycle for the Codex primary Skill."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

from med_autopractice.adapters.ports import AuditSink, ClinicalSystem, TaskStore
from med_autopractice.agent.task_store import InMemoryTaskStore
from med_autopractice.domain.task import (
    AuditEvent, ClinicianApproval, ExecutionReceipt, Proposal, ReviewDecision, Snapshot, Task, TaskPolicy,
    TaskRequest, WorkflowInputRequired,
)
from med_autopractice.medicine.ports import ClinicalKnowledge
from med_autopractice.platform.security import is_windows, open_private_rw


class JsonlAuditSink:
    """Store metadata/refs only; callers choose an approved private location."""

    def __init__(self, path: Path):
        self.path = path
        self._seen_events: set[tuple[str, int]] = set()
        self._seen_identity: tuple[int, int] | None = None
        self._seen_offset: int = 0

    def _index_existing(self, fd: int, identity: os.stat_result) -> None:
        file_id = (identity.st_dev, identity.st_ino)
        if self._seen_identity != file_id or identity.st_size < self._seen_offset:
            self._seen_events.clear()
            self._seen_identity = file_id
            self._seen_offset = 0
        if identity.st_size <= self._seen_offset:
            return
        os.lseek(fd, self._seen_offset, os.SEEK_SET)
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        raw = b"".join(chunks)
        last_nl = raw.rfind(b"\n")
        if last_nl < 0:
            return
        complete = raw[: last_nl + 1]
        for line in complete.splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if isinstance(record, dict):
                task_id = record.get("task_id")
                seq = record.get("sequence")
                if isinstance(task_id, str) and isinstance(seq, int) and not isinstance(seq, bool):
                    self._seen_events.add((task_id, seq))
        self._seen_offset += len(complete)

    def append(self, event: AuditEvent) -> None:
        open_private_rw(self.path)
        flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags, 0o600)
        try:
            identity = os.fstat(fd)
            if not stat.S_ISREG(identity.st_mode):
                raise PermissionError("audit log must be a regular file")
            if not is_windows() and (
                identity.st_uid != os.getuid() or stat.S_IMODE(identity.st_mode) & 0o077
            ):
                raise PermissionError("audit log must be private to its owner")
            self._index_existing(fd, identity)
            event_key = (event.task_id, event.sequence)
            if event_key in self._seen_events:
                return
            encoded = (json.dumps(asdict(event), ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
            view = memoryview(encoded)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
            after_size = os.fstat(fd).st_size
            self._seen_events.add(event_key)
            if after_size == self._seen_offset + len(encoded):
                self._seen_offset = after_size
        finally:
            os.close(fd)


TERMINAL_TASK_STATUSES: frozenset[str] = frozenset({"accepted", "cancelled"})

ALLOWED_TASK_TRANSITIONS: dict[str, frozenset[str]] = {
    "collecting": frozenset({
        "collecting",
        "blocked",
        "needs_input",
        "needs_information",
        "draft_only",
        "review_result",
        "needs_pre_submit_review",
        "ready_to_submit",
        "cancelled",
    }),
    "blocked": frozenset({"collecting", "cancelled"}),
    "needs_input": frozenset({"collecting", "cancelled"}),
    "needs_information": frozenset({"collecting", "cancelled"}),
    "needs_refresh": frozenset({"collecting", "cancelled"}),
    "needs_policy_review": frozenset({"collecting", "cancelled"}),
    "draft_only": frozenset({"collecting", "cancelled"}),
    "review_result": frozenset({"collecting", "accepted", "changes_requested", "cancelled"}),
    "needs_pre_submit_review": frozenset({
        "collecting",
        "needs_policy_review",
        "needs_information",
        "needs_refresh",
        "draft_only",
        "execution_uncertain",
        "cancelled",
    }),
    "ready_to_submit": frozenset({
        "collecting",
        "needs_policy_review",
        "needs_information",
        "needs_refresh",
        "draft_only",
        "execution_uncertain",
        "cancelled",
    }),
    "execution_uncertain": frozenset({
        "execution_uncertain",
        "needs_clinician_acceptance",
    }),
    "needs_clinician_acceptance": frozenset({
        "accepted",
        "changes_requested",
        "execution_uncertain",
        "cancelled",
    }),
    "changes_requested": frozenset({
        "collecting",
        "needs_policy_review",
        "needs_pre_submit_review",
        "ready_to_submit",
        "cancelled",
    }),
    "accepted": frozenset(),
    "cancelled": frozenset(),
}


class TaskEngine:
    def __init__(
        self,
        knowledge: ClinicalKnowledge,
        system: ClinicalSystem,
        audit: AuditSink | None,
        policies: dict[str, TaskPolicy],
        store: TaskStore | None = None,
        *,
        authorize: Callable[[str, TaskRequest, ClinicianApproval | None], bool] | None = None,
        apply_bound: Callable[[Task, ClinicianApproval | None, str | None], ExecutionReceipt] | None = None,
    ):
        self.knowledge = knowledge
        self.system = system
        self.audit = audit
        self.policies = policies
        self.authorize = authorize
        self.apply_bound = apply_bound
        self.store = store if store is not None else InMemoryTaskStore()

    @staticmethod
    def _transition_status(task: Task, target_status: str) -> str:
        current = task.status
        if current in TERMINAL_TASK_STATUSES:
            raise ValueError(f"cannot transition terminal task from {current} to {target_status}")
        allowed = ALLOWED_TASK_TRANSITIONS.get(current)
        if allowed is None or target_status not in allowed:
            raise ValueError(f"illegal task state transition: {current} -> {target_status}")
        task.status = target_status
        return current

    def _require_access(self, action: str, request: TaskRequest,
                        decision: ClinicianApproval | None = None) -> None:
        if self.authorize is not None and self.authorize(action, request, decision) is not True:
            raise PermissionError("deployment refused the clinical action")

    def get(self, task_id: str) -> Task:
        task = self.store.get(task_id)
        if task is None:
            raise KeyError(task_id)
        self._require_access("read", task.effective_request)
        return task

    def list_tasks(
        self, *, status: str | None = None, patient_id: str | None = None, limit: int = 50
    ) -> list[Task]:
        tasks = self.store.list_tasks(status=status, patient_id=patient_id, limit=limit)
        if self.authorize is None:
            return tasks
        return [
            task for task in tasks
            if self.authorize("read", task.effective_request, None) is True
        ]

    def cancel(self, task_id: str, reason: str, *, clinician_id: str | None = None) -> Task:
        task = self.get(task_id)
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("cancellation reason is required")
        if task.status in {"execution_uncertain", "accepted", "cancelled"}:
            raise ValueError(f"cannot cancel task in {task.status} state")
        decision = None
        if clinician_id is not None:
            decision = ClinicianApproval(
                task_id,
                clinician_id,
                task.prepared_digest or "cancelled",
                task.snapshot.revision if task.snapshot else "none",
            )
        self._require_access("cancel", task.effective_request, decision)
        previous_feedback = task.review_feedback
        cleaned_reason = reason.strip()
        previous_status = self._transition_status(task, "cancelled")
        task.review_feedback = cleaned_reason
        refs: tuple[str, ...] = (sha256(cleaned_reason.encode("utf-8")).hexdigest(),)
        if clinician_id is not None:
            refs = (clinician_id, *refs)
        if task.receipt is not None and task.receipt.object_ref:
            refs = (*refs, f"external_draft_retained:{task.receipt.object_ref}")
        previous_revision = task.revision
        try:
            self._event(task, "cancel", "cancelled", refs)
        except Exception:
            if task.revision == previous_revision:
                task.status = previous_status
                task.review_feedback = previous_feedback
            raise
        return task

    def flush_audit(self, task_id: str | None = None) -> int:
        if self.audit is None:
            return 0
        pending_fn = getattr(self.store, "pending_audit_events", None)
        mark_fn = getattr(self.store, "mark_audit_projected", None)
        if not callable(pending_fn) or not callable(mark_fn):
            return 0
        flushed = 0
        for pending in pending_fn(task_id):
            self.audit.append(pending)
            mark_fn(pending.task_id, pending.sequence)
            flushed += 1
        return flushed

    def _event(
        self, task: Task, action: str, outcome: str,
        refs: tuple[str, ...] = (), screenshot_ref: str | None = None,
        resource_version_ref: str | None = None,
    ) -> None:
        event = AuditEvent(
            task_id=task.task_id, sequence=len(task.events) + 1,
            action=action, outcome=outcome,
            at_utc=datetime.now(timezone.utc).isoformat(),
            evidence_refs=refs, screenshot_ref=screenshot_ref, resource_version_ref=resource_version_ref,
        )
        task.events.append(event)
        save_with_outbox = getattr(self.store, "save_with_audit_outbox", None)
        if self.audit is not None and callable(save_with_outbox):
            try:
                save_with_outbox(task, event)
            except Exception:
                task.events.pop()
                raise
            self.flush_audit(task.task_id)
            return
        try:
            self.store.save(task)
        except Exception:
            task.events.pop()
            raise
        if self.audit is not None:
            self.audit.append(event)

    @staticmethod
    def _check_proposal(task: Task, proposal: Proposal) -> None:
        if task.snapshot is None or proposal.subject != task.request.subject:
            raise ValueError("proposal subject does not match the task")
        if proposal.capability_id != task.request.capability_id:
            raise ValueError("proposal capability does not match the task")
        fact_ids = {fact.fact_id for fact in task.snapshot.facts}
        if not set(proposal.cited_fact_ids) <= fact_ids:
            raise ValueError("proposal cites facts outside the observed snapshot")
        if not proposal.payload:
            raise ValueError("proposal payload is empty")
        if proposal.schema_version != "map-proposal.v1" or not proposal.generator_ref:
            raise ValueError("proposal needs a supported schema and generator reference")
        proposal.digest  # Reject payloads that cannot be bound to exact bytes.

    def start(self, request: TaskRequest, *, auto_submit: bool = False) -> Task:
        if not request.request_id or not request.authority_ref:
            raise ValueError("request and authority references are required")
        if request.capability_id not in self.policies:
            raise ValueError("capability has no execution policy")
        self.store.validate_request(request)
        self._require_access("read", request)
        previous = self.store.get_by_request(request.request_id)
        if previous is not None:
            if previous.request != request:
                raise ValueError("request_id already refers to a different task")
            return previous

        task = Task(task_id=uuid4().hex, request=request, policy=self.policies[request.capability_id])
        self._event(task, "request", "accepted", (request.authority_ref,))
        return self._prepare(task, auto_submit=auto_submit)

    @staticmethod
    def _check_snapshot(task: Task, snapshot: Snapshot) -> None:
        if snapshot.subject != task.request.subject or not snapshot.revision or not snapshot.trace_refs:
            raise ValueError("system returned an unbound patient/encounter snapshot")
        if len({fact.fact_id for fact in snapshot.facts}) != len(snapshot.facts):
            raise ValueError("system returned duplicate fact IDs")
        if any(not fact.fact_id or not fact.source_ref for fact in snapshot.facts):
            raise ValueError("system returned facts without source references")

    def refresh(self, task_id: str, *, inputs: dict | None = None) -> Task:
        task = self.get(task_id)
        allowed = {"collecting", "blocked", "needs_input", "needs_information", "needs_refresh",
                   "needs_policy_review", "draft_only", "review_result",
                   "needs_pre_submit_review", "ready_to_submit"}
        if task.policy.expected_system_state is None:
            allowed.add("changes_requested")
        if task.status not in allowed:
            raise ValueError("task cannot be refreshed from this state")
        if task.idempotency_key:
            raise ValueError("a submitted task must use reconciliation or a new request")
        current = self.policies.get(task.request.capability_id)
        if current is None:
            raise PermissionError("workflow is unavailable in this deployment")
        task.policy = current
        if inputs is not None:
            task.input_override = inputs
            self._require_access("read", task.effective_request)
        task.required_input = ()
        task.proposal = None
        task.prepared_digest = None
        task.snapshot = None
        self._transition_status(task, "collecting")
        self._event(task, "refresh", "started")
        return self._prepare(task)

    def _prepare(self, task: Task, *, auto_submit: bool = False) -> Task:
        request = task.effective_request
        policy = task.policy
        try:
            snapshot = self.system.read_context(request.subject, request.capability_id)
            self._check_snapshot(task, snapshot)
            task.snapshot = snapshot
            self._event(task, "read_context", "observed", snapshot.trace_refs)
            covered = {item.scope for item in snapshot.coverage if item.complete}
            missing_scopes = set(policy.required_scopes) - covered
            if missing_scopes and not policy.allow_partial_draft and self.authorize is not None:
                self._transition_status(task, "needs_information")
                self._event(task, "prepare_proposal", task.status)
                return task
            proposal = self.knowledge.propose(request, snapshot)
            self._check_proposal(task, proposal)
            task.proposal = proposal
            task.prepared_digest = proposal.digest
            if missing_scopes:
                if policy.allow_partial_draft:
                    self._transition_status(task, "draft_only")
                    self._event(task, "prepare_proposal", "draft_only", (proposal.digest, "partial_sources"))
                else:
                    self._transition_status(task, "needs_information")
                    self._event(task, "prepare_proposal", task.status, (proposal.digest,))
            elif policy.expected_system_state is None:
                self._transition_status(task, "review_result")
                self._event(task, "prepare_proposal", task.status, (proposal.digest,))
            elif not self.system.can_apply(proposal):
                self._transition_status(task, "draft_only")
                self._event(task, "prepare_proposal", task.status, (proposal.digest,))
            else:
                next_st = "needs_pre_submit_review" if policy.requires_pre_submit_review else "ready_to_submit"
                self._transition_status(task, next_st)
                self._event(task, "prepare_proposal", task.status, (proposal.digest,))
        except WorkflowInputRequired as error:
            self._transition_status(task, "needs_input")
            task.required_input = error.fields
            self._event(task, "prepare_proposal", task.status)
            return task
        except Exception as error:
            self._transition_status(task, "blocked")
            self._event(task, "prepare", "failed", (type(error).__name__,))
            if self.authorize is not None:
                return task
            raise

        if auto_submit and task.status == "ready_to_submit":
            return self.submit(task.task_id)
        return task

    def submit(self, task_id: str, approval: ClinicianApproval | None = None) -> Task:
        task = self.get(task_id)
        if task.status not in {"ready_to_submit", "needs_pre_submit_review"}:
            self._event(task, "system_submit", "rejected_state")
            raise ValueError("task is not ready to submit")
        if self.policies.get(task.request.capability_id) != task.policy:
            self._transition_status(task, "needs_policy_review")
            self._event(task, "pre_submit_check", "policy_changed")
            return task
        assert task.snapshot is not None and task.proposal is not None
        if task.proposal.digest != task.prepared_digest:
            self._event(task, "system_submit", "proposal_changed")
            raise ValueError("proposal changed after preparation")
        policy = task.policy
        if policy.requires_pre_submit_review and (
            approval is None
            or not (
                approval.task_id == task_id
                and bool(approval.clinician_id)
                and approval.proposal_digest == task.proposal.digest
                and approval.facts_revision == task.snapshot.revision
            )
        ):
            self._event(task, "clinician_authorization", "rejected")
            raise ValueError("exact clinician approval is required")
        self._require_access("submit", task.effective_request, approval)
        try:
            current = self.system.read_context(task.request.subject, task.request.capability_id)
        except Exception:
            self._event(task, "pre_submit_refresh", "failed")
            raise
        if not current.trace_refs:
            self._event(task, "pre_submit_refresh", "missing_trace")
            raise ValueError("system refresh has no operation trace")
        self._event(task, "pre_submit_refresh", "observed", current.trace_refs)
        covered = {item.scope for item in current.coverage if item.complete}
        if not set(policy.required_scopes) <= covered:
            self._transition_status(task, "needs_information")
            self._event(task, "pre_submit_check", "incomplete_sources")
            return task
        if current.subject != task.request.subject or current.revision != task.snapshot.revision or (
            self.authorize is not None and (
                current.facts != task.snapshot.facts or current.coverage != task.snapshot.coverage
            )
        ):
            self._transition_status(task, "needs_refresh")
            self._event(task, "pre_submit_check", "stale_facts")
            return task
        if not self.system.can_apply(task.proposal):
            self._transition_status(task, "draft_only")
            self._event(task, "pre_submit_check", "write_unqualified")
            return task
        if approval is not None:
            self._event(
                task, "clinician_authorization", "approved",
                (approval.clinician_id, approval.proposal_digest, approval.facts_revision),
            )

        prior_ref = task.receipt.object_ref if task.receipt else None
        key = f"{task.request.request_id}:{task.proposal.digest}:{task.snapshot.revision}"
        task.idempotency_key = key
        self._transition_status(task, "execution_uncertain")
        self._event(task, "system_submit", "attempted", (key,))
        try:
            receipt = (self.apply_bound(task, approval, prior_ref) if self.apply_bound is not None
                       else self.system.apply(task.proposal, key, prior_ref))
            task.receipt = receipt
            if not receipt.object_ref or not receipt.trace_refs:
                raise ValueError("system submission has no object or operation trace")
            self._event(task, "system_submit", receipt.state, receipt.trace_refs)
            readback = self.system.read_back(receipt, task)
            task.readback = readback
            valid = self._readback_matches(task, receipt, readback, policy)
            next_status = "needs_clinician_acceptance" if valid else "execution_uncertain"
            self._transition_status(task, next_status)
            self._event(task, "system_readback", next_status, readback.trace_refs,
                        readback.screenshot_ref, readback.resource_version_ref)
        except Exception:
            self._transition_status(task, "execution_uncertain")
            self._event(task, "system_execution", "uncertain")
            raise
        return task

    @staticmethod
    def _readback_matches(task: Task, receipt, readback, policy: TaskPolicy) -> bool:
        if task.proposal is None:
            return False
        return (
            task.proposal is not None
            and readback.subject == task.request.subject
            and readback.object_ref == receipt.object_ref
            and readback.proposal_digest == task.proposal.digest
            and json.dumps(readback.visible_payload, ensure_ascii=False, sort_keys=True)
            == json.dumps(task.proposal.payload, ensure_ascii=False, sort_keys=True)
            and readback.state == policy.expected_system_state
            and bool(readback.screenshot_ref or (readback.resource_version_ref and readback.observed_at))
            and bool(readback.trace_refs)
        )

    def reconcile(self, task_id: str) -> Task:
        task = self.get(task_id)
        if task.status != "execution_uncertain" or not task.idempotency_key:
            raise ValueError("task has no uncertain submission to reconcile")
        self._require_access("reconcile", task.effective_request)
        try:
            receipt = self.system.find_submission(task)
        except Exception:
            self._event(task, "reconcile", "lookup_failed")
            raise
        if receipt is None:
            self._event(task, "reconcile", "not_found")
            return task
        if not receipt.object_ref or not receipt.trace_refs:
            self._event(task, "reconcile", "invalid_receipt")
            return task
        task.receipt = receipt
        self._event(task, "reconcile", "found", receipt.trace_refs)
        try:
            readback = self.system.read_back(receipt, task)
        except Exception:
            self._event(task, "reconcile_readback", "failed")
            raise
        task.readback = readback
        policy = task.policy
        next_status = (
            "needs_clinician_acceptance"
            if self._readback_matches(task, receipt, readback, policy)
            else "execution_uncertain"
        )
        self._transition_status(task, next_status)
        self._event(task, "reconcile_readback", task.status, readback.trace_refs,
                    readback.screenshot_ref, readback.resource_version_ref)
        return task

    def review(self, task_id: str, clinician_id: str, *, accepted: bool, feedback: str = "",
               digest: str | None = None) -> Task:
        task = self.get(task_id)
        if self.authorize is not None:
            if task.snapshot is None or not digest or digest != task.prepared_digest:
                raise ValueError("review needs the exact result digest")
            self._require_access("review", task.effective_request, ClinicianApproval(
                task_id, clinician_id, digest, task.snapshot.revision,
            ))
        read_only = task.policy.expected_system_state is None
        if task.status not in {"needs_clinician_acceptance", "review_result"} or not clinician_id:
            self._event(task, "clinician_review", "rejected_state")
            raise ValueError("verified system readback and clinician identity are required")
        if (
            task.proposal is None or task.prepared_digest != task.proposal.digest
            or (not read_only and (task.readback is None or task.receipt is None
                                   or not self._readback_matches(task, task.receipt, task.readback, task.policy)))
        ):
            self._event(task, "clinician_review", "stale_evidence")
            raise ValueError("proposal or system evidence changed before review")
        if not accepted and not feedback.strip():
            self._event(task, "clinician_review", "missing_feedback")
            raise ValueError("correction feedback is required")
        if accepted and self.authorize is not None and not read_only:
            latest = self.system.read_back(task.receipt, task)
            if not self._readback_matches(task, task.receipt, latest, task.policy):
                self._transition_status(task, "execution_uncertain")
                self._event(task, "clinician_review", "target_changed", latest.trace_refs)
                return task
        next_status = "accepted" if accepted else "changes_requested"
        previous_feedback = task.review_feedback
        previous_status = self._transition_status(task, next_status)
        task.review_feedback = None if accepted else feedback
        task.reviews.append(ReviewDecision(
            clinician_id=clinician_id, accepted=accepted,
            proposal_digest=task.prepared_digest,
            screenshot_ref=task.readback.screenshot_ref if task.readback else None,
            resource_version_ref=task.readback.resource_version_ref if task.readback else None,
            feedback=feedback, at_utc=datetime.now(timezone.utc).isoformat(),
        ))
        refs = (clinician_id,) if accepted else (clinician_id, sha256(feedback.encode()).hexdigest())
        previous_revision = task.revision
        try:
            self._event(task, "clinician_review", next_status, refs)
        except Exception:
            if task.revision == previous_revision:
                task.reviews.pop()
                task.status = previous_status
                task.review_feedback = previous_feedback
            raise
        return task

    def revise(self, task_id: str, proposal: Proposal) -> Task:
        task = self.get(task_id)
        if task.status != "changes_requested" or task.proposal is None:
            self._event(task, "revise_proposal", "rejected_state")
            raise ValueError("task has no requested correction")
        if self.policies.get(task.request.capability_id) != task.policy:
            self._transition_status(task, "needs_policy_review")
            self._event(task, "revise_proposal", "policy_changed")
            return task
        try:
            self._check_proposal(task, proposal)
        except ValueError:
            self._event(task, "revise_proposal", "invalid_proposal")
            raise
        if proposal.digest == task.proposal.digest:
            self._event(task, "revise_proposal", "unchanged")
            raise ValueError("correction must change the proposal")
        policy = task.policy
        if policy.expected_system_state is None:
            raise ValueError("read-only results must be regenerated from their sources")
        next_status = "needs_pre_submit_review" if policy.requires_pre_submit_review else "ready_to_submit"
        previous = (
            task.proposal,
            task.prepared_digest,
            task.readback,
            task.review_feedback,
            task.idempotency_key,
            task.status,
        )
        superseded_key = task.idempotency_key
        task.proposal = proposal
        task.prepared_digest = proposal.digest
        task.readback = None
        task.review_feedback = None
        # Clear the superseded submission's idempotency_key while retaining task.receipt.object_ref,
        # so stale-facts refresh() is unblocked if clinical facts advance before the revised draft is submitted.
        task.idempotency_key = None
        self._transition_status(task, next_status)
        refs = (proposal.digest, f"superseded_key:{superseded_key}") if superseded_key else (proposal.digest,)
        previous_revision = task.revision
        try:
            self._event(task, "revise_proposal", next_status, refs)
        except Exception:
            if task.revision == previous_revision:
                (
                    task.proposal,
                    task.prepared_digest,
                    task.readback,
                    task.review_feedback,
                    task.idempotency_key,
                    task.status,
                ) = previous
            raise
        return task
