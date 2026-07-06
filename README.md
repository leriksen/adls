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

The deployment is **data-driven**: the storage account is the unit, and the root
config fans every resource out over `var.storage` with `for_each`, so there is no
per-account code. Names are derived rather than written — the resource group is
`<project>arg`, each storage account `<rg>dl<sequence_no>`, its identity
`tftest-umi-<sequence_no>`, and the backup vault `<rg>bv`.

The **storage account is the hub**, and everything else exists to fill, feed,
guard or gate it. Around each account: **containers and paths** hold the data;
**queues and Event Grid** form a blob-event pipeline; **SFTP** provides
controlled ingress; a **Data Protection vault** backs the account up; an
**automation runbook** toggles SFTP on and off; and the **context modules**
supply per-environment values (tags, retention, what's enabled). The
[architecture diagram](docs/images/architecture.svg) shows the whole shape at
once; everything lives in the single resource group, whose lifecycle is the
blast radius for a `destroy`.

Two ideas recur in the detail below, so they're worth stating once:

- **Identity.** Each storage account carries its own **user-assigned** managed
  identity; the Event Grid topic, the backup vault and the automation account
  each get a **system-assigned** one. Every role grant is scoped to a single
  resource and kept least-privilege.
- **Ordering.** Azure RBAC is eventually consistent, so the apply assigns roles,
  waits (`time_sleep.rbac_wait`), then does ACL and data-plane work. This is why
  several resources `depends_on` their role assignments — skip the wait and
  operations 403 on not-yet-propagated permissions.

### The storage account

The hub: one **HNS-enabled ADLS Gen2** account per `var.storage[]` entry —
StorageV2, LRS, `shared_access_key_enabled = false` and
`default_to_oauth_authentication = true`, so the data plane is **OAuth-only, with
no account keys**. SFTP is switched on per the entry's `sftp_enabled`. Grants made
*on* the account:

- **Terraform executor SP → Storage Blob Data Owner** — so the apply can set
  POSIX ACLs on filesystems and paths;
- optional **Snowflake / SA-integration SP → Storage Blob Data Contributor** —
  only where their object IDs are set in config;
- **writer SP → Reader** on account `01`, and **writer + reader SP → Reader** at
  resource-group scope — management-plane visibility for tooling and the test
  suite, no data access.

### What the account holds

**Filesystems and paths** (`adls-filesystem`) are the account's containers and
nested directory paths, each stamped with the POSIX ACLs from config. The module
`depends_on` the Blob Data Owner grant and the `rbac_wait` so ACLs apply cleanly,
and it publishes a `container_names` output the backup instance consumes. On
`destroy` it **recursively deletes directory contents** so non-empty containers
don't 409. One container, conventionally `deadletter`, is the sink Event Grid
writes failed deliveries to.

**Queues** (`sa-queue`) come in pairs per account: one or more **event queues**
and a **deadletter** queue. The event queue is the delivery target for the
account's Event Grid subscription; the deadletter queue is its paired failure
sink. Where a `notification_integration_sp` is set, it is granted **Storage Queue
Data Contributor** on the event queues only, so a downstream consumer can read
events.

### The blob-event pipeline

Event Grid turns blob writes into queue messages: a `BlobCreated` on a container
becomes a message on that account's event queue. Terraform enables a
system-assigned identity on the topic and grants it two roles — **Storage Queue
Data Message Sender** on the event queue (to enqueue events) and **Storage Blob
Data Contributor** on the `deadletter` container (to write dead-letters). See
[Event Grid pipeline](#event-grid-pipeline) for the delivery flow, filters and
gating.

### SFTP ingress

On SFTP-enabled accounts, `sftp-local-users` creates **local users** homed on a
container directory (`home_directory`), authenticating with **SSH keys** rather
than account keys and authorized **purely by POSIX ACL**
(`allow_acl_authorization`). Their reach is exactly the ACLs on the path they're
homed at. See [Access model](#access-model-sftp--posix-acl) for the push/pull
permission model.

### Backup and automation

Both are operational concerns, gated by environment config:

- **Backup** protects the **non-SFTP** account. A Data Protection vault
  (`<rg>bv`, VaultStore/LRS) with an `adlsBlobServices` policy (daily, retention
  from the `environment` module) and a backup instance targeting the account's
  containers. The vault identity is granted **Storage Account Backup
  Contributor** on the protected account — required before the instance can
  register the datasource — and the instance reads its container list from the
  filesystem module's `container_names` output, so it can't run before the
  containers exist. Soft-delete follows the environment: off in lower envs (so
  deleted instances don't pin the vault), on in `prd`.
- **Automation** (lower environments only) is an Automation account (`<rg>aa`)
  plus a `<sa>_sftp_toggle` PowerShell runbook per SFTP-enabled account. It
  **flips SFTP on and off on demand** (SFTP is billed while enabled), so its
  identity is granted **Storage Account Contributor** on each SFTP-enabled
  account — a management-plane role, since toggling SFTP is a property change,
  not a data operation.

### Working with `var.storage`

The full schema lives in `terraform/vars.auto.tfvars.json` — that file is the
source of truth, not this README. What's worth knowing is the **model** it
encodes:

- **The account is the unit.** `var.storage` is a list, one object per storage
  account. Adding an account is adding a list entry; the root config fans every
  resource (identity, filesystems, queues, Event Grid, SFTP, backup) out over
  that list with `for_each`, so there is no per-account code to touch.
- **The data describes intent, the modules decide mechanics.** An entry says
  *what* an account should contain — its containers, the directory paths and
  their ACLs, the queues, the SFTP users — and the modules translate that into
  Azure resources. Keep decisions like retry policy or ACL permissions in the
  data; don't reach for `count`/conditionals in the root.

A few couplings are load-bearing and easy to get wrong, because they cross
between fields rather than living in one:

- **ACLs reference identities by object ID.** Container/path ACL entries that
  name a principal use the writer/reader SP IDs declared at the top of the
  tfvars (`adls_writer_object_id` / `adls_reader_object_id`) — the same IDs the
  [test suite](#tests) authenticates as. Change the SP, change both places.
- **Dead-lettering needs a real container.** A queue's `sa_deadletter_container`
  and Event Grid's dead-letter target must name a container that also appears in
  `containers` (conventionally `deadletter`), or delivery failures have nowhere
  to land.
- **SFTP users must be homed on a path that exists.** A user's `home_directory`
  has to correspond to a container/path in the same entry, and its reach is
  whatever the ACLs on that path grant — the account's `sftp_enabled` flag only
  opens the door.

---

## Event Grid pipeline

![Event Grid pipeline](docs/images/event-flow.svg)

This section is about the **delivery behaviour**; the topic identity and its
grants are covered under [The blob-event pipeline](#the-blob-event-pipeline).

Each storage account has an Event Grid **system topic** (discovered at plan time
via `azapi`). The `eg-subscription` module wires `BlobCreated` events to the
account's **event queue** with:

- **subject / advanced filters** (e.g. container prefix and file extension),
- a **retry policy**, and
- **dead-lettering** to the account's `deadletter` filesystem on delivery failure.

Subscription creation is **gated on the topic's managed identity being active** —
a two-pass discovery in `locals.tf`: the first pass enables the identity, the
second confirms it before the subscription is created. Until the identity is
confirmed the subscription is skipped rather than failing the run.

---

## Access model (SFTP + POSIX ACL)

![Access model](docs/images/access-model.svg)

Data-plane access is governed **entirely by POSIX ACLs** — there are no account
keys, and SFTP local users and the DataLake service principals are scoped the
same way, by the ACLs on the path they touch. A typical push/pull pair:

- **push user** — create/write, and (as POSIX owner of what it creates) delete
  its own files; cannot delete its home directory or navigate above it.
- **pull user** — read/list only via the `other r-x` ACL; no upload/mkdir/delete.

The same directory tree is reachable by the writer and reader DataLake service
principals (writer with `rwx` deeper in the path, reader with read/list only).
All of this is verified against a live deployment by the [test suite](#tests).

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
| `test_adls_writer.py` | writer SP allow/deny across the `ccr-stage01` hierarchy |
| `test_adls_reader.py` | reader SP read/list, and denied writes / cross-container listing |
| `test_sftp_push.py` | `sftpuser0` (push) upload/create/delete-own in inbound, denied rmdir / navigate-up |
| `test_sftp_pull.py` | `sftpuser1` (pull) read/download from outbound, denied upload/mkdir/delete |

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
node producer.js   # upload blobs to ccr-stage01 / silver (fires BlobCreated)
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
