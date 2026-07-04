# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

All Terraform commands run from the `terraform/` directory. The backend is HCP
Terraform (remote execution), so a workspace must be selected — the workspace
name is `adls-<env>` via a backend `prefix`, selected by the CLI workspace name.

```bash
cd terraform

# Select the environment (CLI workspace "dev" -> HCP workspace "adls-dev")
export TF_WORKSPACE=dev

terraform init                     # connects to HCP, installs modules/providers
terraform validate
terraform fmt -recursive           # format in place (-check to verify only)

terraform plan                     # remote plan; run URL is printed
terraform apply -auto-approve      # remote apply
terraform destroy -auto-approve    # remote destroy

# Target a single module
terraform plan -target=module.sa
```

Runs execute remotely in HCP Terraform (org `leif-lab3`). The run URL is printed
at the top of every plan/apply — open it to watch or review in the browser.

## Environment setup

- **Remote runs (default):** Azure credentials come from the org-level `azure`
  **variable set** in HCP (auto-attached to every workspace). The `environment`
  Terraform variable is supplied by the workspace/varset. Local `TF_VAR_*` /
  `ARM_*` env vars are **not** forwarded to remote runs.
- **Local tooling** (the `tests/` suite, the `eventgrid/` scripts, ad-hoc `az`):
  source the dotfile-backed env script first.

```bash
source terraform/env-dev.sh   # exports ARM_CLIENT_ID/SECRET/SUBSCRIPTION_ID/TENANT_ID (+ TF_VAR_env)
```

Required (git-ignored) dotfiles in `terraform/`: `.client_id_dev`, `.key_dev`,
`.subscription_id`, `.tenant_id`, `.pat`. The test suite additionally reads
credentials from `tests/` (see `tests/env-test.sh`).

## Architecture

Terraform environment overlay that provisions Azure Data Lake Storage Gen2
infrastructure: two ADLS Gen2 storage accounts, an Event Grid blob-event
pipeline, SFTP local users, Data Protection backup, and an SFTP-toggle
automation runbook. Storage shape (accounts, containers, paths, queues, SFTP
users) is data-driven from `var.storage` (`terraform/vars.auto.tfvars.json`).

**Root config (`terraform/*.tf`) — what actually deploys:**

| File | Resources |
|------|-----------|
| `rg.tf` | Resource group `<project>arg` (e.g. `adlsarg`) + Reader role assignments |
| `sa.tf` | Storage accounts + UMIs, ADLS filesystems/paths, queues, per-SA RBAC, `time_sleep.rbac_wait`, PEP approve/deny |
| `sftp.tf` | SFTP local users (per SFTP-enabled SA) |
| `eg.tf` | Event Grid system-topic subscription (BlobCreated → queue), gated on topic managed-identity readiness |
| `automation.tf` | Automation account + SFTP-toggle runbook (lower environments only) |
| `backup.tf` | Data Protection vault + `adlsBlobServices` policy + backup instance (protects the non-SFTP SA) |
| `locals.tf` | `storage_map` and derived maps (queues, filters, Event Grid gating, backup target) |
| `context.tf` | Instantiates the context modules |
| `data.tf` | `azurerm_client_config`, Event Grid system-topic discovery via `azapi` |
| `kv.tf`, `vnet.tf`, `access.tf` | Placeholders — currently empty (no Key Vault / CMK / VNet is provisioned) |

**Modules — all published to the `leif-lab3` private registry** and referenced
via `localterraform.com/leif-lab3/terraform-azurerm-*`:
`storage-account`, `adls-filesystem`, `sa-queue`, `eg-subscription`,
`pep-approve`, `pep-deny`, `sftp-local-users`, `backup-vault`,
`backup-vault-policy`, `backup-vault-instance-adls`.

**Context modules are local, in-tree** at `terraform/modules/context/`:

```
terraform/modules/context/
  globals/        ← constants across all envs: location, tags, project,
                    rbac_propagation_sleep, ADLS ACL group object IDs
  environment/    ← per-environment maps + outputs: tags, backup_soft_delete_enabled,
                    automation_enabled, backup_retention_duration
  subscription/   ← subscription context (NP = non-production)
```

Environment- and subscription-specific decisions live in these modules as
per-env maps and are consumed via `module.environment.*` / `module.global.*` —
avoid re-introducing inline `var.environment ==`/`contains([...])` checks or
duplicated object IDs in the root.

## Key conventions

- **Backend:** HCP Terraform `remote` backend, org `leif-lab3`, workspace
  `prefix = "adls-"` (so CLI workspace `dev` → HCP workspace `adls-dev`). State
  lives in HCP; do not add a local backend or commit `*.tfstate`.
- **Naming:** derived, not hard-coded — RG is `${module.global.project}arg`,
  storage accounts `${rg}dl${sequence_no}` (e.g. `adlsargdl01`), UMIs
  `tftest-umi-${sequence_no}`, backup vault `${rg}bv`.
- **Providers:** azurerm `~>4.0` (`storage_use_azuread = true`, no RP
  registration), azapi `~>2.0`, time `~>0.9`, tls `~>4.0` (see
  `.terraform.lock.hcl`).
- **Environment selection:** the root `environment` variable (valid: `dev`,
  `sit`, `uat`, `prd`) drives context-module lookups; it is a workspace/varset
  variable for remote runs.
- **Teardown:** `adls-filesystem` recursively deletes directory contents on
  destroy (REST, via `ARM_*` env creds) and backup-vault soft-delete is off
  outside prod, so `terraform destroy` is one-shot in lower environments.

## Tests & tooling

- `tests/` — pytest suites that assert **live** POSIX-ACL and SFTP behaviour
  against a deployed environment (`test_adls_writer/reader`, `test_sftp_push/pull`).
  Run with `bash tests/run_tests.sh` after sourcing `terraform/env-dev.sh`.
- `eventgrid/` — Node.js `producer.js` / `consumer.js` / `cleanup.js` for
  exercising the Event Grid pipeline and clearing blob content pre-destroy.
- `scripts/` — thin `terraform_*.sh` convenience wrappers (not required).
