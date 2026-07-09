locals {
  automation_enabled = module.environment.automation_enabled
  sftp_automation_map = local.automation_enabled ? {
    for k, v in local.storage_map : k => v if try(v.sftp_enabled, false)
  } : {}
}

resource "azurerm_automation_account" "aa" {
  for_each = local.automation_enabled ? { aa = {} } : {}

  name                = "${azurerm_resource_group.arg.name}aa"
  location            = module.global.location
  resource_group_name = azurerm_resource_group.arg.name
  sku_name            = "Basic"
  tags                = module.environment.tags

  identity {
    type = "SystemAssigned"
  }
}

# ---------------------------------------------------------------------------
# Least-privilege custom role for the SFTP-toggle runbook.
#
# The runbook only calls Set-AzStorageAccount -EnableSftp, which needs
# Microsoft.Storage/storageAccounts read + write. This custom role deliberately
# excludes listKeys, delete, and blob/queue data actions that the built-in
# "Storage Account Contributor" role would otherwise grant to the runbook
# identity (least privilege / audit finding F2).
# ---------------------------------------------------------------------------
resource "azurerm_role_definition" "sftp_toggle" {
  count       = local.automation_enabled ? 1 : 0
  name        = "${azurerm_resource_group.arg.name}-sftp-toggle"
  scope       = azurerm_resource_group.arg.id
  description = "Read and write storage account properties only (SFTP toggle). No key access, no delete."

  permissions {
    actions = [
      "Microsoft.Storage/storageAccounts/read",
      "Microsoft.Storage/storageAccounts/write",
    ]
    not_actions = []
  }

  assignable_scopes = [azurerm_resource_group.arg.id]
}

resource "azurerm_role_assignment" "aa_sftp_toggle" {
  for_each = local.sftp_automation_map

  principal_id       = azurerm_automation_account.aa["aa"].identity[0].principal_id
  role_definition_id = azurerm_role_definition.sftp_toggle[0].role_definition_resource_id
  scope              = module.sa[each.key].id
}

resource "azurerm_automation_runbook" "sftp_toggle" {
  for_each = local.sftp_automation_map

  name                    = "${azurerm_resource_group.arg.name}dl${each.key}_sftp_toggle"
  location                = module.global.location
  resource_group_name     = azurerm_resource_group.arg.name
  automation_account_name = azurerm_automation_account.aa["aa"].name
  log_verbose             = false
  log_progress            = false
  runbook_type            = "PowerShell"
  tags                    = module.environment.tags

  content = templatefile("${path.module}/runbooks/sftp_toggle.ps1", {
    resource_group_name  = azurerm_resource_group.arg.name
    storage_account_name = "${azurerm_resource_group.arg.name}dl${each.key}"
  })
}
