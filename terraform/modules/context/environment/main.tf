module "globals" {
  source = "../globals"
}

locals {
  env_sub = {
    dev = "NP"
  }

  # Whether the Data Protection backup vault keeps soft delete enabled. Off in
  # lower environments so deleted backup instances don't pin the policy/vault
  # (one-shot teardown); on in production for recoverability.
  backup_soft_delete_enabled = {
    dev = false
    sit = false
    uat = false
    prd = true
  }

  # Deploy the SFTP-toggle automation only in lower environments.
  automation_enabled = {
    dev = true
    sit = false
    uat = false
    prd = false
  }

  # Vault-tier backup retention (ISO 8601 duration); longer in production.
  backup_retention_duration = {
    dev = "P30D"
    sit = "P30D"
    uat = "P30D"
    prd = "P90D"
  }
}

module "subscription" {
  source       = "../subscription"
  subscription = local.env_sub[var.environment]
}
