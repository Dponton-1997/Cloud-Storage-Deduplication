import csv
import hashlib
import io
import os
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch, create_autospec, MagicMock

import dropbox
import execute_batch as batch


from synthetic_fixture import create_fixture

fixture_dir = tempfile.TemporaryDirectory()
manifest = create_fixture(fixture_dir.name).resolve()
raw = manifest.read_bytes()

rows = list(csv.DictReader(
    io.StringIO(raw.decode("utf-8-sig"))
))

candidates = [
    r for r in rows
    if r["decision"] == "REMOVE_CANDIDATE"
]

approval = (
    f"DELETE {len(candidates)} "
    f"{hashlib.sha256(raw).hexdigest()[:12]}"
)


class BatchFailureTests(unittest.TestCase):

    def setUp(self):
        self.scanner = create_autospec(
            dropbox.Dropbox,
            instance=True,
            spec_set=True
        )

        self.db = create_autospec(
            dropbox.Dropbox,
            instance=True,
            spec_set=True
        )

        self.db.files_get_metadata.return_value = MagicMock(
            spec=dropbox.files.DeletedMetadata
        )

        self.verify = MagicMock(
            side_effect=lambda db, row: row["sha256"]
        )

    def run_failure(self, exception):
        original = Path.cwd()

        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)

                with (
                    patch.object(batch, "MANIFEST", manifest),
                    patch.object(batch, "clients",
                                 return_value=(self.scanner, None)),
                    patch.object(batch, "executor_client",
                                 return_value=self.db),
                    patch.object(batch, "validate_live"),
                    patch.object(batch, "validate_metadata"),
                    patch.object(batch, "verify_content",
                                 self.verify),
                    patch("builtins.input",
                          return_value=approval),
                    patch.object(sys, "argv",
                                 ["execute_batch.py", "--apply"])
                ):
                    with self.assertRaises(exception):
                        batch.main()

                journals = list(
                    Path(".").glob("batch_predelete_*.json")
                )

                verified = list(
                    Path(".").glob("batch_verified_*.json")
                )

                summaries = list(
                    Path(".").glob("batch_summary_*.json")
                )

                self.assertEqual(len(summaries), 0)

                for journal in journals:
                    checksum = Path(str(journal) + ".sha256")

                    self.assertTrue(checksum.exists())

                    self.assertEqual(
                        hashlib.sha256(
                            journal.read_bytes()
                        ).hexdigest(),
                        checksum.read_text().strip()
                    )

                return len(journals), len(verified)

            finally:
                os.chdir(original)

    def test_revision_conflict(self):
        self.db.files_delete_v2.side_effect = RuntimeError(
            "Simulated revision conflict"
        )

        journals, verified = self.run_failure(RuntimeError)

        self.assertEqual(journals, 1)
        self.assertEqual(verified, 0)
        self.assertEqual(
            self.db.files_delete_v2.call_count, 1
        )

    def test_keeper_integrity_failure(self):
        self.verify.side_effect = SystemExit(
            "Simulated SHA256 mismatch"
        )

        journals, verified = self.run_failure(SystemExit)

        self.assertEqual(journals, 0)
        self.assertEqual(verified, 0)
        self.db.files_delete_v2.assert_not_called()

    def test_deleted_state_unconfirmed(self):
        self.db.files_get_metadata.return_value = None

        journals, verified = self.run_failure(SystemExit)

        self.assertEqual(journals, 1)
        self.assertEqual(verified, 0)
        self.assertEqual(
            self.db.files_delete_v2.call_count, 1
        )

    def test_network_interruption(self):
        self.db.files_delete_v2.side_effect = ConnectionError(
            "Simulated network interruption"
        )

        journals, verified = self.run_failure(ConnectionError)

        self.assertEqual(journals, 1)
        self.assertEqual(verified, 0)
        self.assertEqual(
            self.db.files_delete_v2.call_count, 1
        )

    def test_post_deletion_integrity_failure(self):
        self.verify.side_effect = [
            candidates[0]["sha256"],
            SystemExit("Simulated post-deletion mismatch")
        ]

        journals, verified = self.run_failure(SystemExit)

        self.assertEqual(journals, 1)
        self.assertEqual(verified, 0)
        self.assertEqual(
            self.db.files_delete_v2.call_count, 1
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)