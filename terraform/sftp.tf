module "sftp_local_users" {
  for_each = local.sftp_configs
  source   = "localterraform.com/leif-lab3/terraform-azurerm-sftp-local-users/azurerm"
  version  = "0.1.0"

  storage_account_id = module.sa[each.key].id
  sftp_users         = each.value
}
