# Cloud Storage Deduplication and Integrity Management

## Overview

A Python-based storage management project designed to identify redundant
files across local storage, Google Drive, and Dropbox while preserving
data integrity and enforcing controlled remediation.

## Objectives

- Reduce redundant storage consumption.
- Identify duplicates using cryptographic content verification.
- Separate discovery from destructive operations.
- Implement auditable change-control procedures.
- Validate retained files before and after remediation.

## Technologies

- Python 3.11+
- PowerShell
- Google Drive API
- Dropbox API
- OAuth 2.0
- SHA-256
- CSV and JSON reporting
- Python unittest and mock

## Architecture

```mermaid
flowchart TD
    A[Local Storage] --> D[Read-Only Scanner]
    B[Google Drive] --> D
    C[Dropbox] --> D
    D --> E[Metadata Inventory]
    E --> F[Size-Based Candidate Filtering]
    F --> G[SHA-256 Content Verification]
    G --> H[Duplicate Report]
    H --> I[Reviewed Remediation Manifest]
    I --> J[Explicit Approval]
    J --> K[Controlled Dropbox Executor]
    K --> L[Recovery Journal]
    L --> M[Revision-Guarded Deletion]
    M --> N[Post-Deletion Verification]
    N --> O[Audit Summary]
```

## Operational Results

The original private implementation was validated against live
cloud storage.

| Metric | Result |
|---|---:|
| Total files inventoried | 177,898 |
| Google Drive files | 108,768 |
| Dropbox files | 69,130 |
| Total storage inventoried | 3,969.41 GiB |
| Google Drive duplicate groups identified | 26,153 |
| Google Drive redundant files identified | 38,446 |
| Controlled batch removals | 13 |
| Retained files verified | 3 |
| Logical storage removed | 12.77 GiB |

Logical storage removal does not necessarily represent immediate
billable storage savings due to provider retention policies.

## Security and Change Control

- Read-only scanner authorization.
- Separate write-authorized executor credentials.
- Manifest checksum validation.
- Explicit human approval.
- File identity and revision validation.
- Pre-deletion recovery journals.
- Post-deletion SHA-256 verification.
- Fail-stop behavior on unexpected conditions.
- Final batch reconciliation.
- Credentials and operational reports excluded from version control.

## Repository Structure

| File | Purpose |
|---|---|
| dedupe.py | Read-only inventory and duplicate discovery |
| dropbox_auth.py | Read-only Dropbox authentication |
| dropbox_auth_write.py | Separate executor authentication |
| executor_client.py | Write-authorized API client |
| execute_pilot.py | Controlled single-file remediation |
| execute_batch.py | Controlled batch remediation |
| synthetic_fixture.py | Synthetic test manifest generation |
| test_batch_failures.py | Automated failure-handling tests |
| requirements.txt | Python dependencies |

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Local Demonstration

Create a disposable directory containing duplicate files and run:

```powershell
.\.venv\Scripts\python.exe dedupe.py --local .\sample --report results.csv
```

The scanner produces a duplicate report without modifying scanned files.

## Automated Testing

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_batch_failures
```

Five automated tests validate:

- Revision conflicts.
- Keeper integrity failures.
- Unconfirmed deletion.
- Network interruptions.
- Post-deletion verification failures.

The tests use synthetic manifests and mocked cloud API clients.
Live credentials are not required.

## Limitations

This repository is a sanitized portfolio edition of the original
private implementation.

The scanner is read-only and rejects apply mode. The remediation
executors retain batch-specific proof-of-concept logic and live
deletion functionality. They are not general-purpose production tools.

Private manifests, credentials, operational journals, and personal
file identifiers are excluded.

The operational metrics describe the original private implementation.
The published edition was validated using local regression testing
and synthetic automated tests.

## Skills Demonstrated

- Infrastructure automation
- Cloud API integration
- Storage lifecycle management
- Data integrity verification
- Identity and access management
- Least-privilege design
- Change management
- Operational auditing
- Automated testing
- Failure handling and recovery planning

## Author

David Ponton
