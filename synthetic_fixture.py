import csv
import hashlib
from pathlib import Path


def create_fixture(directory):
    manifest = Path(directory) / "synthetic_manifest.csv"
    rows = []

    for group, count in {"63": 6, "397": 7, "702": 3}.items():
        content = f"Synthetic test content {group}".encode()
        sha256 = hashlib.sha256(content).hexdigest()
        native_hash = hashlib.sha256(
            hashlib.sha256(content).digest()
        ).hexdigest()

        keeper_id = f"id:test-{group}-0"
        keeper_path = f"/test/group-{group}/original.txt"

        for index in range(count):
            path = (
                keeper_path if index == 0 else
                f"/test/group-{group}/copy-{index}.txt"
            )

            rows.append({
                "group_id": group,
                "provider": "dropbox",
                "id": f"id:test-{group}-{index}",
                "name": Path(path).name,
                "size": len(content),
                "version": f"test-rev-{group}-{index}",
                "algorithm": "dropbox_content_hash",
                "hash": native_hash,
                "status": "VERIFIED",
                "full_path": path,
                "path_status": "RESOLVED",
                "metadata_status": "VERIFIED",
                "live_status": "VERIFIED",
                "validation_issues": "",
                "sha256": sha256,
                "computed_native_hash": native_hash,
                "bytes_verified": len(content),
                "content_status": "VERIFIED",
                "group_status": "MATCH",
                "decision": (
                    "KEEP" if index == 0
                    else "REMOVE_CANDIDATE"
                ),
                "keeper_id": keeper_id,
                "keeper_path": keeper_path,
                "reason": "Synthetic test fixture",
                "approval_status": "TEST_ONLY"
            })

    with manifest.open(
        "w", newline="", encoding="utf-8"
    ) as file:
        writer = csv.DictWriter(
            file, fieldnames=list(rows[0])
        )
        writer.writeheader()
        writer.writerows(rows)

    checksum = hashlib.sha256(
        manifest.read_bytes()
    ).hexdigest()

    Path(str(manifest) + ".sha256").write_text(
        checksum, encoding="utf-8"
    )

    return manifest
