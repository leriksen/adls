resource "azurerm_resource_group" "arg" {
  location = module.global.location
  name     = "${module.global.project}arg"
  tags     = module.environment.tags
}

# adls_writer_object_id / adls_reader_object_id are AAD *group* object IDs
# (ADLS_Write / ADLS_Reader). principal_type = "Group" avoids the principal
# lookup race the provider otherwise hits on freshly-referenced groups.
resource "azurerm_role_assignment" "adls_writer_rg_reader" {
  count = var.adls_writer_object_id != null ? 1 : 0

  principal_id         = var.adls_writer_object_id
  principal_type       = "Group"
  role_definition_name = "Reader"
  scope                = azurerm_resource_group.arg.id
}

resource "azurerm_role_assignment" "adls_reader_rg_reader" {
  count = var.adls_reader_object_id != null ? 1 : 0

  principal_id         = var.adls_reader_object_id
  principal_type       = "Group"
  role_definition_name = "Reader"
  scope                = azurerm_resource_group.arg.id
}
