import argparse
import csv
import hashlib
import io
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import dropbox
from executor_client import executor_client

MANIFEST = Path("pilot_manifest.csv")
GROUP = "702"
KEEPER = "/example/original.bin"
CANDIDATE = "/example/duplicate.bin"


def require(condition, message):
    if not condition:
        raise SystemExit("BLOCKED: " + message)


def write_report(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())

    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    with Path(str(path) + ".sha256").open("x") as f:
        f.write(digest + "\n")
        f.flush()
        os.fsync(f.fileno())


def validate_metadata(meta, row):
    require(
        isinstance(meta, dropbox.files.FileMetadata),
        "Target is not a file."
    )

    checks = {
        "id": meta.id == row["id"],
        "revision": meta.rev == row["version"],
        "path": meta.path_display == row["full_path"],
        "size": meta.size == int(row["size"]),
        "native_hash": meta.content_hash == row["hash"]
    }

    require(all(checks.values()), str(checks))
    return meta


def validate_live(db, row):
    return validate_metadata(
        db.files_get_metadata(row["id"]), row
    )


def verify_content(db, row):
    meta, response = db.files_download(row["id"])

    digest = hashlib.sha256()
    count = 0

    with response:
        validate_metadata(meta, row)

        for chunk in response.iter_content(
            chunk_size=4 * 1024 * 1024
        ):
            if chunk:
                digest.update(chunk)
                count += len(chunk)

    require(count == int(row["size"]), "Byte count mismatch.")
    require(
        digest.hexdigest() == row["sha256"],
        "SHA256 mismatch."
    )

    validate_live(db, row)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    raw = MANIFEST.read_bytes()

    expected = Path(
        str(MANIFEST) + ".sha256"
    ).read_text(encoding="utf-8-sig").strip().lower()

    actual = hashlib.sha256(raw).hexdigest()

    require(actual == expected, "Manifest checksum mismatch.")
    print("MANIFEST INTEGRITY PASSED")

    rows = list(csv.DictReader(
        io.StringIO(raw.decode("utf-8-sig"))
    ))

    require(len(rows) == 17, "Unexpected manifest size.")
    require(
        len({r["id"] for r in rows}) == 17,
        "Duplicate file IDs."
    )

    keepers = [
        r for r in rows
        if r["group_id"] == GROUP
        and r["decision"] == "KEEP"
    ]

    candidates = [
        r for r in rows
        if r["group_id"] == GROUP
        and r["decision"] == "REMOVE_CANDIDATE"
        and r["full_path"] == CANDIDATE
    ]

    require(len(keepers) == 1, "Invalid keeper count.")
    require(len(candidates) == 1, "Invalid candidate count.")

    keeper = keepers[0]
    candidate = candidates[0]

    require(keeper["full_path"] == KEEPER, "Wrong keeper.")
    require(keeper["id"] != candidate["id"], "Same file ID.")
    require(candidate["keeper_id"] == keeper["id"], "Keeper mismatch.")
    require(candidate["keeper_path"] == KEEPER, "Keeper path mismatch.")

    for row in (keeper, candidate):
        require(row["provider"] == "dropbox", "Wrong provider.")
        require(row["live_status"] == "VERIFIED", "Unverified metadata.")
        require(row["content_status"] == "VERIFIED", "Unverified content.")
        require(row["group_status"] == "MATCH", "Group mismatch.")
        require(not row["validation_issues"], "Validation issues.")

    for field in ("size", "hash", "sha256"):
        require(
            keeper[field] == candidate[field],
            "Duplicate mismatch: " + field
        )

    db = executor_client()

    validate_live(db, keeper)
    validate_live(db, candidate)

    print("LIVE METADATA VALIDATION PASSED")
    print("KEEP:", KEEPER)
    print("REMOVE:", CANDIDATE)
    print("Potential recovery:",
          round(int(candidate["size"]) / 1024**3, 3),
          "GiB")

    if not args.apply:
        print("DRY RUN PASSED")
        print("No cloud files modified.")
        return

    print("Verifying keeper content before deletion...")
    verify_content(db, keeper)
    print("KEEPER SHA256 PASSED")

    confirmation = input(
        "Type DELETE ONE to approve this candidate: "
    )

    require(confirmation == "DELETE ONE", "Approval denied.")

    validate_live(db, keeper)
    validate_live(db, candidate)

    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        + "_" + uuid.uuid4().hex[:8]
    )

    journal = Path(f"canary_predelete_{run_id}.json")

    report = {
        "manifest": str(MANIFEST),
        "manifest_sha256": actual,
        "group_id": GROUP,
        "keeper": keeper,
        "candidate": candidate,
        "approval": confirmation,
        "status": "PREDELETE"
    }

    write_report(journal, report)
    print("Recovery journal:", journal)

    try:
        validate_live(db, keeper)
        validate_live(db, candidate)

        result = db.files_delete_v2(
            candidate["id"],
            parent_rev=candidate["version"]
        )

        validate_metadata(result.metadata, candidate)
        print("REVISION-GUARDED DELETE PASSED")

        deleted = db.files_get_metadata(
            CANDIDATE,
            include_deleted=True
        )

        require(
            isinstance(deleted, dropbox.files.DeletedMetadata),
            "Deleted state not confirmed."
        )

        print("DELETED STATE VERIFIED")

        print("Verifying retained original...")
        retained_hash = verify_content(db, keeper)

        print("POST-DELETION SHA256 PASSED")

        report.update({
            "status": "PASSED",
            "deleted_state_verified": True,
            "keeper_sha256": retained_hash,
            "logical_bytes_removed": int(candidate["size"])
        })

        output = Path(f"canary_verified_{run_id}.json")
        write_report(output, report)

        print("Report:", output)
        print("CANARY EXECUTION PASSED")
        print("Only one removal candidate processed.")

    except BaseException:
        print("STOP: Execution or verification interrupted.")
        print("Deletion state may require investigation.")
        print("Recovery journal:", journal)
        print("Do not rerun until reviewed.")
        raise


if __name__ == "__main__":
    main()
