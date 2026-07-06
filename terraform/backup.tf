# ---------------------------------------------------------------------------
# Backup for the non-SFTP data lake storage account (SA "02")
#
# Uses the privately-published modules in the leif-lab3 registry:
#   - backup-vault               → Data Protection backup vault
#   - backup-vault-policy        → backup policy (adlsBlobServices datasource)
#   - backup-vault-instance-adls → ADLS Gen2 backup instance (azapi)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Backup vault (LocallyRedundant, VaultStore) with a SystemAssigned identity
# ---------------------------------------------------------------------------
module "backup_vault" {
  source  = "localterraform.com/leif-lab3/terraform-azurerm-backup-vault/azurerm"
  version = "0.1.1"

  name                = "${azurerm_resource_group.arg.name}bv"
  resource_group_name = azurerm_resource_group.arg.name
  location            = module.global.location

  datastore_type = "VaultStore"
  redundancy     = "LocallyRedundant"

  # Per-environment policy (see modules/context/environment): off in lower envs
  # so deleted backup instances don't pin the policy/vault; on in production.
  soft_delete_enabled = module.environment.backup_soft_delete_enabled

  identity = {
    type = "SystemAssigned"
  }

  tags = module.environment.tags
}

# ---------------------------------------------------------------------------
# RBAC: vault identity → Storage Account Backup Contributor on SA 02
# Required before the backup instance can register the datasource.
# ---------------------------------------------------------------------------
resource "azurerm_role_assignment" "backup_vault_sa_contributor" {
  principal_id         = module.backup_vault.principal_id
  role_definition_name = "Storage Account Backup Contributor"
  scope                = module.sa[local.backup_sa_key].id
}

# ---------------------------------------------------------------------------
# ADLS Gen2 backup policy (adlsBlobServices). Daily schedule, 30-day
# vault-tier retention.
# ---------------------------------------------------------------------------
module "backup_policy" {
  source  = "localterraform.com/leif-lab3/terraform-azurerm-backup-vault-policy/azurerm"
  version = "0.2.1"

  name            = "${azurerm_resource_group.arg.name}dl${local.backup_sa_key}-policy"
  vault_id        = module.backup_vault.id
  datasource_type = "adlsBlobServices"

  backup_repeating_time_intervals  = ["R/2024-01-01T02:00:00+00:00/P1D"]
  vault_default_retention_duration = module.environment.backup_retention_duration

  # Whole-module dependency (not just vault_id). The backup_vault module deletes
  # the vault via a settings template-deployment that only references the vault
  # resource, so on destroy it can race the policy deletion and fail with
  # UserErrorDppBackupVaultNotEmpty. Depending on the whole module forces the
  # vault teardown to run only AFTER this policy is gone.
  depends_on = [module.backup_vault]
}

# ---------------------------------------------------------------------------
# Backup instance — protects SA 02's containers under the policy above
# ---------------------------------------------------------------------------
module "backup_instance_adls" {
  source  = "localterraform.com/leif-lab3/terraform-azurerm-backup-vault-instance-adls/azurerm"
  version = "0.1.1"

  name               = "${azurerm_resource_group.arg.name}dl${local.backup_sa_key}-backup"
  vault_id           = module.backup_vault.id
  location           = module.global.location
  storage_account_id = module.sa[local.backup_sa_key].id
  backup_policy_id   = module.backup_policy.id

  # Container names come from the filesystem module's resource-derived output,
  # so the backup instance implicitly depends on SA 02's containers existing
  # before Azure Backup validates them (else it fails with
  # UserErrorIncorrectContainersSelectedForOperation, "0 of 3 containers found").
  storage_account_container_names = module.adls_filesystem[local.backup_sa_key].container_names

  # Destroy ordering — Azure Backup teardown is otherwise not one-shot:
  #  - module.backup_vault: the vault's settings template-deployment deletes the
  #    vault, so it must run only after this instance is gone (else
  #    UserErrorDppBackupVaultNotEmpty).
  #  - module.sa_queue: Azure Backup puts a CanNotDelete lock on the protected
  #    storage account; its queues 409 with ScopeLocked until this instance is
  #    deleted and releases the lock, so they must tear down after the instance.
  depends_on = [
    azurerm_role_assignment.backup_vault_sa_contributor,
    module.backup_vault,
    module.sa_queue,
  ]
}
