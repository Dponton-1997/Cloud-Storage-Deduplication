import argparse
import csv
import hashlib
import io
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import dropbox

from dedupe import clients
from executor_client import executor_client
from execute_pilot import (
    require,
    write_report,
    validate_metadata,
    validate_live,
    verify_content
)

MANIFEST = Path("batch_manifest.csv")

EXPECTED_GROUPS = {
    "63": 6,
    "397": 7,
    "702": 3
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    raw = MANIFEST.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()

    expected = Path(
        str(MANIFEST) + ".sha256"
    ).read_text(encoding="utf-8-sig").strip().lower()

    require(actual == expected, "Manifest checksum mismatch.")

    rows = list(csv.DictReader(
        io.StringIO(raw.decode("utf-8-sig"))
    ))

    require(len(rows) == 16, "Unexpected manifest size.")
    require(
        len({r["id"] for r in rows}) == 16,
        "Duplicate file IDs."
    )

    require(
        len({r["full_path"].casefold() for r in rows}) == 16,
        "Duplicate file paths."
    )

    require(
        Counter(r["group_id"] for r in rows) == EXPECTED_GROUPS,
        "Unexpected group composition."
    )

    print("MANIFEST INTEGRITY PASSED")

    keepers = {}
    candidates = []

    for row in rows:
        require(row["provider"] == "dropbox", "Wrong provider.")
        require(row["live_status"] == "VERIFIED", "Unverified metadata.")
        require(row["content_status"] == "VERIFIED", "Unverified content.")
        require(row["group_status"] == "MATCH", "Group mismatch.")
        require(not row["validation_issues"], "Validation issues.")
        require(row["id"].startswith("id:"), "Invalid ID.")
        require(bool(row["version"]), "Missing revision.")
        require(row["full_path"].startswith("/"), "Invalid path.")
        require(
            row["algorithm"] == "dropbox_content_hash",
            "Wrong hash algorithm."
        )
        require(
            bool(re.fullmatch(r"[0-9a-f]{64}", row["sha256"])),
            "Invalid SHA256."
        )
        require(
            bool(re.fullmatch(r"[0-9a-f]{64}", row["hash"])),
            "Invalid native hash."
        )
        require(
            int(row["bytes_verified"]) == int(row["size"]),
            "Verified byte count mismatch."
        )

        group = row["group_id"]

        if row["decision"] == "KEEP":
            require(group not in keepers, "Multiple keepers.")
            keepers[group] = row

        elif row["decision"] == "REMOVE_CANDIDATE":
            candidates.append(row)

        else:
            raise SystemExit("BLOCKED: Unknown decision.")

    require(len(keepers) == 3, "Invalid keeper count.")
    require(len(candidates) == 13, "Invalid candidate count.")

    for candidate in candidates:
        keeper = keepers[candidate["group_id"]]

        require(candidate["id"] != keeper["id"], "Same file ID.")
        require(candidate["keeper_id"] == keeper["id"], "Keeper mismatch.")
        require(
            candidate["keeper_path"] == keeper["full_path"],
            "Keeper path mismatch."
        )

        for field in ("size", "hash", "sha256"):
            require(
                candidate[field] == keeper[field],
                "Duplicate mismatch: " + field
            )

    scanner, _ = clients()

    for index, row in enumerate(rows, 1):
        validate_live(scanner, row)
        print(f"[{index}/16] LIVE VERIFIED")

    total_bytes = sum(int(r["size"]) for r in candidates)

    print("\n=== BATCH PLAN ===")

    for group, keeper in keepers.items():
        print(f"\nGROUP {group}")
        print("KEEP:", keeper["full_path"])

        for candidate in candidates:
            if candidate["group_id"] == group:
                print("REMOVE:", candidate["full_path"])

    print("\nKeepers:", len(keepers))
    print("Removal candidates:", len(candidates))
    print("Potential recovery:", round(total_bytes / 1024**3, 2), "GiB")

    if not args.apply:
        print("BATCH DRY RUN PASSED")
        print("No cloud files modified.")
        return

    approval = f"DELETE {len(candidates)} {actual[:12]}"
    print("Required approval:", approval)

    confirmation = input("Enter approval exactly: ")
    require(confirmation == approval, "Approval denied.")

    db = executor_client()

    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        + "_" + uuid.uuid4().hex[:8]
    )

    completed = []
    recovered = 0

    for index, candidate in enumerate(candidates, 1):
        keeper = keepers[candidate["group_id"]]

        print(f"\n[{index}/{len(candidates)}]")
        print("KEEP:", keeper["full_path"])
        print("REMOVE:", candidate["full_path"])

        journal = Path(
            f"batch_predelete_{run_id}_{index:02d}.json"
        )

        report = {
            "manifest": str(MANIFEST),
            "manifest_sha256": actual,
            "group_id": candidate["group_id"],
            "keeper": keeper,
            "candidate": candidate,
            "approval": confirmation,
            "status": "PREDELETE"
        }

        try:
            verify_content(scanner, keeper)
            validate_live(db, keeper)
            validate_live(db, candidate)

            write_report(journal, report)
            print("Recovery journal:", journal)

            validate_live(db, keeper)
            validate_live(db, candidate)

            result = db.files_delete_v2(
                candidate["id"],
                parent_rev=candidate["version"]
            )

            validate_metadata(result.metadata, candidate)

            deleted = db.files_get_metadata(
                candidate["full_path"],
                include_deleted=True
            )

            require(
                isinstance(deleted, dropbox.files.DeletedMetadata),
                "Deleted state not confirmed."
            )

            retained_hash = verify_content(scanner, keeper)

            report.update({
                "status": "PASSED",
                "deleted_state_verified": True,
                "keeper_sha256": retained_hash,
                "logical_bytes_removed": int(candidate["size"])
            })

            output = Path(
                f"batch_verified_{run_id}_{index:02d}.json"
            )

            write_report(output, report)

            completed.append(candidate["id"])
            recovered += int(candidate["size"])

            print("CANDIDATE PASSED")
            print("Recovered GiB:", round(recovered / 1024**3, 3))

        except BaseException:
            print("BATCH STOPPED")
            print("Completed:", len(completed))
            print("Recovery journal:", journal)
            print("Do not rerun until reconciled.")
            raise

    for keeper in keepers.values():
        verify_content(scanner, keeper)

    require(
        len(completed) == len(candidates),
        "Incomplete batch."
    )

    require(
        recovered == total_bytes,
        "Recovery byte count mismatch."
    )

    summary = {
        "status": "PASSED",
        "manifest": str(MANIFEST),
        "manifest_sha256": actual,
        "completed_ids": completed,
        "keepers_verified": len(keepers),
        "logical_bytes_removed": recovered
    }

    output = Path(f"batch_summary_{run_id}.json")
    write_report(output, summary)

    print("\nBATCH EXECUTION PASSED")
    print("Duplicates removed:", len(completed))
    print("Keepers verified:", len(keepers))
    print("Logical GiB removed:", round(recovered / 1024**3, 3))
    print("Summary:", output)


if __name__ == "__main__":
    main()
