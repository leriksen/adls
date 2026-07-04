# ADLS Gen2 Data Platform

Terraform for an Azure **Data Lake Storage Gen2** platform: two ADLS Gen2 storage
accounts, an Event Grid blob-event pipeline, SFTP local users with POSIX-ACL
scoping, Data Protection backup, and an SFTP-toggle automation runbook — driven
entirely from a data-shaped `var.storage` definition and deployed through **HCP
Terraform** with per-environment context modules.

![Architecture](docs/images/architecture.svg)

---

## Contents

- [Overview](#overview)
- [What gets deployed](#what-gets-deployed)
- [Event Grid pipeline](#event-grid-pipeline)
- [Access model (SFTP + POSIX ACL)](#access-model-sftp--posix-acl)
- [Modules](#modules)
- [Backend & credentials](#backend--credentials)
- [Running Terraform](#running-terraform)
- [Tests](#tests)
- [`eventgrid/` driver scripts](#eventgrid-driver-scripts)
- [Teardown](#teardown)
- [Repository layout](#repository-layout)

---

## Overview

The root config in `terraform/` is a thin orchestrator. Almost every resource
comes from a **published registry module** (`localterraform.com/leif-lab3/terraform-azurerm-*`),
and the shape of the deployment — how many storage accounts, their containers,
directory paths, queues and SFTP users — is data, defined in
`terraform/vars.auto.tfvars.json` (`var.storage`).

Environment- and subscription-specific decisions (tags, backup retention,
soft-delete, whether automation deploys) live in **in-tree context modules** and
are looked up per environment, so the root never hard-codes `var.environment ==`
checks.

> **Not currently provisioned:** `kv.tf`, `vnet.tf` and `access.tf` are
> placeholders — there is no Key Vault / customer-managed-key or virtual network
> in the current deployment. Storage uses Microsoft-managed keys with
> `shared_access_key_enabled = false` and OAuth-only data-plane access.

---

## What gets deployed

Names are derived: the resource group is `${project}arg` (→ `adlsarg`), storage
accounts are `${rg}dl${sequence_no}` (→ `adlsargdl01`, `adlsargdl02`), identities
`tftest-umi-${sequence_no}`, and the backup vault `${rg}bv`.

| Area | Resources |
|------|-----------|
| **Resource group** | `adlsarg` (australiasoutheast) + Reader role assignments for the ADLS reader/writer SPs |
| **Storage accounts** | `adlsargdl01` (SFTP enabled) and `adlsargdl02` — StorageV2, HNS/ADLS Gen2, LRS, `shared_access_key_enabled = false`, `default_to_oauth_authentication = true`, each with a user-assigned identity |
| **Filesystems — dl01** | `landing`, `reference`, `staging`, `deadletter` |
| **Filesystems — dl02** | `silver`, `gold`, `deadletter` |
| **Paths (dl01)** | `dev01`, `dev01/inbound`, `dev01/inbound/sterling` with POSIX ACLs (SFTP home) |
| **Queues** | dl01: `raw-events` + `deadletter`; dl02: `curated-events` + `deadletter` |
| **SFTP local users (dl01)** | `sftpuser0` (push) and `sftpuser1` (pull) |
| **Event Grid** | Per-SA system-topic subscription: `BlobCreated` → event queue, with subject/advanced filters and blob dead-lettering |
| **Automation** | `adlsargaa` automation account + `<sa>_sftp_toggle` PowerShell runbook — **lower environments only** |
| **Backup** | Data Protection vault `adlsargbv` + `adlsBlobServices` policy + backup instance protecting the non-SFTP account (`adlsargdl02`) |
| **RBAC** | Blob Data Owner (Terraform SP), Queue Data Message Sender (Event Grid identity), Storage Account Backup Contributor (vault identity), Storage Account Contributor (automation identity), plus optional Snowflake / integration / notification SP grants |

A `time_sleep.rbac_wait` gates filesystem/path creation until storage role
assignments have propagated (avoids 403s on ACL operations).

---

## Event Grid pipeline

![Event Grid pipeline](docs/images/event-flow.svg)

Each storage account has an Event Grid **system topic** (discovered at plan time
via `azapi`). The `eg-subscription` module wires `BlobCreated` events to the
account's event queue (`raw-events` / `curated-events`) with:

- **subject / advanced filters** (e.g. container prefix and file extension),
- a **retry policy**, and
- **dead-lettering** to the account's `deadletter` filesystem on delivery failure.

Subscription creation is gated until the system topic's managed identity is
active (a two-pass discovery in `locals.tf`), and that identity is granted
**Storage Queue Data Message Sender** on the target queue.

---

## Access model (SFTP + POSIX ACL)

![Access model](docs/images/access-model.svg)

`adlsargdl01` exposes SFTP with two local users homed at
`landing/dev01/inbound/sterling`, scoped purely by POSIX ACLs:

- **`sftpuser0` (push)** — create/write, and (as POSIX owner of what it creates)
  delete its own files; cannot delete its home directory or navigate above it.
- **`sftpuser1` (pull)** — read/list only via the `other r-x` ACL; no
  upload/mkdir/delete.

The same directory tree is exercised by two DataLake service principals (writer
with `rwx` in `inbound`/`sterling`, reader with read/list only). All of this is
verified against a live deployment by the [test suite](#tests).

---

## Modules

**Published** (private registry `leif-lab3`, consumed via `localterraform.com`):

| Module | Purpose |
|--------|---------|
| `terraform-azurerm-storage-account` | StorageV2 + HNS + user-assigned identity |
| `terraform-azurerm-adls-filesystem` | Gen2 filesystems + directory paths + ACLs (recursive delete on destroy) |
| `terraform-azurerm-sa-queue` | Storage queue |
| `terraform-azurerm-eg-subscription` | Event Grid system-topic subscription |
| `terraform-azurerm-sftp-local-users` | SFTP local users + ACL authorization |
| `terraform-azurerm-pep-approve` / `-pep-deny` | Private-endpoint connection placeholders |
| `terraform-azurerm-backup-vault` | Data Protection backup vault |
| `terraform-azurerm-backup-vault-policy` | Backup policy (`blobServices` or `adlsBlobServices`) |
| `terraform-azurerm-backup-vault-instance-adls` | ADLS Gen2 backup instance |

**In-tree context modules** (`terraform/modules/context/`):

| Module | Provides |
|--------|----------|
| `globals` | `location`, `project`, `tags`, `rbac_propagation_sleep`, ADLS ACL group object IDs |
| `environment` | per-env maps + outputs: `tags`, `backup_soft_delete_enabled`, `automation_enabled`, `backup_retention_duration` |
| `subscription` | subscription context (`NP` = non-production) |

Add per-environment behaviour by extending the `environment` module's maps and
referencing `module.environment.*` — not with inline conditionals in the root.

---

## Backend & credentials

State and runs live in **HCP Terraform** (org `leif-lab3`) using the `remote`
backend with a workspace **prefix**:

```hcl
backend "remote" {
  organization = "leif-lab3"
  hostname     = "app.terraform.io"
  workspaces { prefix = "adls-" }
}
```

The CLI workspace name selects the HCP workspace: `dev` → **`adls-dev`**.

- **Remote runs** get Azure credentials and the `environment` variable from the
  org-level **`azure` variable set** (auto-attached to every workspace). Local
  `TF_VAR_*` / `ARM_*` are *not* forwarded to remote runs.
- **Local tooling** (tests, `eventgrid/`, `az`) reads dotfiles via
  `source terraform/env-dev.sh`. Required git-ignored files in `terraform/`:
  `.client_id_dev`, `.key_dev`, `.subscription_id`, `.tenant_id`, `.pat`.

HCP auth for the CLI comes from `~/.terraform.d/credentials.tfrc.json`
(`terraform login`).

---

## Running Terraform

```bash
cd terraform
export TF_WORKSPACE=dev          # → HCP workspace adls-dev

terraform init                   # connect to HCP, install modules & providers
terraform validate
terraform fmt -check -recursive

terraform plan                   # remote plan — run URL printed at the top
terraform apply -auto-approve    # remote apply
```

Every plan/apply prints a run URL
(`https://app.terraform.io/app/leif-lab3/adls-dev/runs/run-...`) — open it to
watch or review the run.

---

## Tests

`tests/` contains a **pytest** suite that asserts real POSIX-ACL and SFTP
behaviour against a **live** environment (it does not mock Azure):

| File | Validates |
|------|-----------|
| `test_adls_writer.py` | writer SP allow/deny across the `landing` hierarchy |
| `test_adls_reader.py` | reader SP read/list, and denied writes / cross-container listing |
| `test_sftp_push.py` | `sftpuser0` upload/create/delete-own, denied rmdir / navigate-up |
| `test_sftp_pull.py` | `sftpuser1` read/download, denied upload/mkdir/delete |

Fixtures create a per-run scratch dir + seed file and **clean up exactly what
they create** (in reverse order, via an admin client) so a run leaves no residue.

```bash
source terraform/env-dev.sh
bash tests/run_tests.sh          # POSIX + SFTP suites in parallel; writes report.md
```

The runner provisions a venv from `tests/requirements.txt` and reads extra
credentials (reader/writer SP secrets, SFTP keys) via `tests/env-test.sh`.

---

## `eventgrid/` driver scripts

Node.js scripts to exercise the pipeline end-to-end (auth via the same `ARM_*`
env vars — `source terraform/env-dev.sh` first):

```bash
cd eventgrid && npm install
node producer.js   # upload blobs to landing / silver (fires BlobCreated)
node consumer.js   # poll raw-events / curated-events, then delete the blob
node cleanup.js    # recursively delete all blob content (run before destroy)
```

---

## Teardown

`terraform destroy -auto-approve` is designed to be **one-shot in lower
environments**:

- `adls-filesystem` **recursively deletes directory contents on destroy** (via
  the ADLS REST API using the `ARM_*` service-principal credentials in the run
  environment), so non-empty directories don't 409.
- The backup vault's **soft-delete is off outside `prd`**
  (`module.environment.backup_soft_delete_enabled`), so deleted backup instances
  don't pin the policy/vault.

In `prd`, soft-delete is on: a destroy requires disabling vault soft-delete and
removing the (soft-)deleted backup instance before the policy/vault will delete.

---

## Repository layout

```
adls/
├── terraform/                 # root config — run all terraform here
│   ├── *.tf                   # rg, sa, sftp, eg, automation, backup, context, locals, ...
│   ├── vars.auto.tfvars.json  # var.storage — the data-driven deployment shape
│   └── modules/context/       # in-tree globals / environment / subscription
├── tests/                     # live pytest ACL + SFTP suites (+ run_tests.sh)
├── eventgrid/                 # Node.js producer / consumer / cleanup
├── docs/images/               # architecture / event-flow / access-model SVGs
└── CLAUDE.md                  # guidance for Claude Code
```

> `scripts/` holds thin `terraform_*.sh` wrappers and is not required — use the
> `terraform` commands above directly.
