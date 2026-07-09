# ADLS Access-Control Compliance Report

**Environment:** `adls-dev` (subscription `2884ad0b…`, RG `adlsarg`, NP/non-prod)
**Date:** 2026-07-09
**Prepared by:** Access & Compliance review
**Scope:** All AAD and SFTP-local-user access to storage accounts `adlsargdl01`
(SFTP-enabled) and `adlsargdl02` (curated/backup-protected), covering RBAC role
assignments, ADLS Gen2 POSIX ACLs, and SFTP `permission_scope` grants.

---

## 1. Executive summary

A least-privilege review identified nine findings (F1–F9). Four were remediated
in this change (F1, F2, F3, F8) plus two code-hygiene items (F9), and the ADLS
data-plane consumer model was restructured from individual service principals to
**AAD groups**. Three items remain as recorded recommendations (F5, F6, and
decommissioning of superseded SPs).

Post-change verification: **38/38 live tests pass** (24 POSIX ACL + 14 SFTP),
and Azure RBAC state confirms every intended grant.

---

## 2. Identities

### Created during this engagement (AAD)
| Object | Object ID | Purpose |
|---|---|---|
| SP `snowflake_sp` | `3e694d46-449e-4d07-a19a-72ee92792319` | Real Snowflake data-plane identity |
| Group `ADLS_Write` | `39ed111b-231e-4f6f-9371-5c0a64a029ad` | Writer data-plane role (RBAC + ACL) |
| Group `ADLS_Reader` | `0776fa5b-af57-4808-a1f2-080e5847c806` | Reader data-plane role (RBAC + ACL) |
| SP `adls-writer-sp` | member of `ADLS_Write` | Workload/test identity |
| SP `adls-reader-sp` | member of `ADLS_Reader` | Workload/test identity |

### Pre-existing
| Identity | Object ID | Notes |
|---|---|---|
| Terraform deploy SP | `49089378-3b8e-4dbe-8b19-9f31d3c7645a` | Holds Blob Data Owner (deploy) |
| Old writer SP | `cb749d2f-…` | **Superseded** — no longer referenced |
| Old reader SP | `d6c71411-…` | **Superseded** — no longer referenced |
| Automation MI | `080572c8-…` | SFTP-toggle runbook |
| Backup vault MI | (system) | SA02 backup |
| Event Grid MI | (per topic) | BlobCreated → queue delivery |

---

## 3. Findings & disposition

| ID | Sev | Finding | Disposition |
|----|-----|---------|-------------|
| **F1** | 🔴 High | `snowflake_sp` object ID was identical to the Terraform deploy SP (which already holds Blob Data Owner) → the "Snowflake" Contributor grant landed on the deployer; separation of duties broken and grant redundant. | **Remediated.** New dedicated Snowflake SP created; `snowflake_sp` (SA01+SA02) repointed to `3e694d46…`. Deploy SP retains only Blob Data Owner. |
| **F2** | 🟠 Med | SFTP-toggle runbook MI held **Storage Account Contributor** (key-regen, delete, networking) to flip one property. | **Remediated.** Custom role `adlsarg-sftp-toggle` (only `Microsoft.Storage/storageAccounts` read+write) created and assigned; Contributor removed. |
| **F3** | 🟡 Med | `adls_writer_sa_reader` (Reader on SA01) fully redundant with the RG-scoped Reader; also asymmetric. | **Remediated.** Assignment deleted. |
| **F5** | 🟡 Med | Writer *and* reader held ACLs on inbound **and** outbound **and** the orphaned `ccr-stage01/dev01` tree — broader than any single role. | **Open recommendation.** Footprint preserved under the group restructure; role-narrowing deferred (see §5). |
| **F6** | 🟢 Low | Snowflake granted **Contributor** (write+delete) on the SFTP SA (SA01). Analytics consumers typically need read-only, curated SA only. | **Open recommendation.** Grant left as Contributor per instruction; recommend Reader + SA02-only (see §5). |
| **F8** | ℹ️ Info | Base owning-group ACEs (`group::`) granted `r-x` to an unbound owning group — a latent standing grant. | **Remediated.** All base `group::` ACEs set to `---`; access now flows only through named group ACEs. |
| **F9** | ℹ️ Info | Dead `local.deadletter_queues`; stale comments referencing nonexistent `me_dlq_reader` / `me_blob_owner` / `me_queue_contributor`. | **Remediated.** Dead local removed; comments corrected. |

*(F4 — deploy SP standing Blob Data Owner on both SAs — accepted: required for
Terraform to manage paths/ACLs. F7 — Event Grid MI Blob Data Contributor on the
deadletter container — accepted: Contributor is the documented requirement for
Event Grid dead-lettering.)*

---

## 4. Data-plane model after remediation

Writer/reader access is now **group-based**: ADLS ACLs carry named `group` ACEs
for `ADLS_Write` / `ADLS_Reader`; membership (via `adls-writer-sp` /
`adls-reader-sp`) resolves access. This replaces per-SP `user` ACEs and enables
membership-based lifecycle management without touching the storage config.

| Principal | Grant (post-change) |
|---|---|
| `ADLS_Write` group | RG **Reader**; ACL rwx across ccr-stage01 tree + both SFTP `dev01` paths |
| `ADLS_Reader` group | RG **Reader**; ACL r-x across the same locations |
| Snowflake SP | Blob Data Contributor on SA01 + SA02 |
| Deploy SP | Blob Data Owner on SA01 + SA02 (only) |
| Automation MI | **custom** `adlsarg-sftp-toggle` (read+write storageAccounts) on SA01 |
| SFTP push `sftpuser0` | scope Create/Write/List on `ccr-stage01-inbound` |
| SFTP pull `sftpuser1` | scope Read/List on `ccr-stage01-outbound` |
| Backup vault MI | Storage Account Backup Contributor on SA02 |

---

## 5. Residual risks / recommendations

1. **F5 — narrow writer/reader ACLs to actual roles.** If `ADLS_Write` is a
   promotion engine, scope it to rwx on the two SFTP `dev01` paths and drop the
   `ccr-stage01/dev01` tree; scope `ADLS_Reader` to read the results location
   only. Deferred pending confirmation of each group's production role.
2. **F6 — tighten Snowflake.** Recommend Storage Blob Data **Reader** on **SA02
   only** (drop SA01/Contributor) once confirmed Snowflake reads curated data
   only.
3. **Decommission superseded SPs** `cb749d2f…` and `d6c71411…` from the tenant —
   no longer referenced by any config.
4. **Operational note (backup lock).** Modifying *any* role assignment scoped to
   SA02 requires temporarily lifting the Azure Backup `CanNotDelete` lock
   (`AzureBackupLock-DoNotDelete`). During this change the lock was lifted to
   replace the Snowflake grant and **restored immediately afterward** (verified
   present). Prefer batching SA02 RBAC changes to minimise the unlocked window.

---

## 6. Verification evidence

- `terraform apply` converged cleanly (custom role + reassignment; group-based RG
  Reader; `adls_writer_sa_reader` destroyed; Snowflake principal replaced on both
  SAs; 6 filesystem/path ACL updates).
- **Tests:** `bash tests/run_posix_tests.sh` → 24/24; `bash tests/run_sftp_tests.sh`
  → 14/14 (writer/reader now authorize via group membership; SFTP unaffected).
- **RBAC (az):**
  - SA01/SA02 Blob Data Contributor = `3e694d46…` (Snowflake); Blob Data Owner =
    `49089378…` (deploy) only.
  - Automation MI role on SA01 = `adlsarg-sftp-toggle` (custom).
  - RG Reader principals = `39ed111b…` (ADLS_Write), `0776fa5b…` (ADLS_Reader).
- **Lock:** `AzureBackupLock-DoNotDelete` present on SA02 after the change.
