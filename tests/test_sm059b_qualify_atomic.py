from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from med_autopractice.domain.task import SubjectRef
from med_autopractice.workflows import site_qualify as sq
from med_autopractice.workflows.site_qualify import QualificationCheckItem


class TestSiteQualifyAtomicOrdering(unittest.TestCase):
    def _seed_site(self, root: Path) -> Path:
        site_dir = root / "site-a"
        site_dir.mkdir(parents=True, exist_ok=True)
        deps = {
            "profile_id": "site-a",
            "dependencies": [
                {"id": "save_inpatient_note_draft", "state": "observed"},
                {"id": "readback_inpatient_note", "state": "observed"},
            ],
        }
        (site_dir / "dependencies.json").write_text(json.dumps(deps, indent=2) + "\n", encoding="utf-8")
        return site_dir

    def test_report_persistence_failure_aborts_before_promoting_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site_dir = self._seed_site(Path(tmp))
            report_path = Path(tmp) / "reports" / "qual.json"
            subject = SubjectRef("site-a", "P-1", "E-1")
            ok_item = lambda name: QualificationCheckItem(name, True, "ok", {})

            with (
                mock.patch.object(sq, "_check_identity_binding", return_value=ok_item("identity_binding")),
                mock.patch.object(sq, "_check_multipage_collection", return_value=ok_item("multipage_collection")),
                mock.patch.object(
                    sq,
                    "_check_chinese_long_text_and_readback",
                    return_value=(ok_item("chinese_long_text_entry"), ok_item("readback_consistency")),
                ),
                mock.patch.object(sq, "_check_human_interrupt", return_value=ok_item("human_interrupt_and_recovery")),
                mock.patch.object(sq, "_write_json_atomic", side_effect=OSError("disk full during report write")),
            ):
                with self.assertRaises(OSError):
                    sq.run_qualification_suite(
                        site_dir,
                        driver=mock.MagicMock(),
                        subject=subject,
                        promote=True,
                        report_path=report_path,
                    )

            after_deps = json.loads((site_dir / "dependencies.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [d["state"] for d in after_deps["dependencies"]],
                ["observed", "observed"],
            )

    def test_report_is_verified_on_disk_strictly_before_locked_dependency_promotion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site_dir = self._seed_site(Path(tmp))
            report_path = Path(tmp) / "reports" / "qual.json"
            subject = SubjectRef("site-a", "P-1", "E-1")
            ok_item = lambda name: QualificationCheckItem(name, True, "ok", {})
            events: list[str] = []
            real_promote = sq.promote_qualified_dependencies

            def checked_promote(*args, **kwargs):
                self.assertTrue(report_path.is_file(), "QualificationReport must exist on disk before promotion")
                persisted = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertEqual(persisted["schema_version"], "map-qualification-report.v1")
                events.append("promote")
                return real_promote(*args, **kwargs)

            with (
                mock.patch.object(sq, "_check_identity_binding", return_value=ok_item("identity_binding")),
                mock.patch.object(sq, "_check_multipage_collection", return_value=ok_item("multipage_collection")),
                mock.patch.object(
                    sq,
                    "_check_chinese_long_text_and_readback",
                    return_value=(ok_item("chinese_long_text_entry"), ok_item("readback_consistency")),
                ),
                mock.patch.object(sq, "_check_human_interrupt", return_value=ok_item("human_interrupt_and_recovery")),
                mock.patch.object(sq, "promote_qualified_dependencies", side_effect=checked_promote),
            ):
                report = sq.run_qualification_suite(
                    site_dir,
                    driver=mock.MagicMock(),
                    subject=subject,
                    promote=True,
                    report_path=report_path,
                )

            self.assertEqual(events, ["promote"])
            self.assertTrue(report.passed)
            self.assertEqual(report.promoted_dependencies, ("save_inpatient_note_draft", "readback_inpatient_note"))
            after_deps = json.loads((site_dir / "dependencies.json").read_text(encoding="utf-8"))
            self.assertEqual([d["state"] for d in after_deps["dependencies"]], ["qualified", "qualified"])


if __name__ == "__main__":
    unittest.main()
