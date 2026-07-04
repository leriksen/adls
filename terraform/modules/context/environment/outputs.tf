output "tags" {
  value = merge(
    module.subscription.tags,
    {
      environment = var.environment
    }
  )
}

output "env_sub" {
  value = local.env_sub[var.environment]
}

output "backup_soft_delete_enabled" {
  value = local.backup_soft_delete_enabled[var.environment]
}

output "automation_enabled" {
  value = local.automation_enabled[var.environment]
}

output "backup_retention_duration" {
  value = local.backup_retention_duration[var.environment]
}
