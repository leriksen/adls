output "rbac_propagation_sleep" {
  value = "10s"
}

output "project" {
  value = "adls"
}

output "tags" {
  value = {
    project      = "ADLS"
    project_code = "ADLS001"
    costcentre   = "00001"
  }
}

output "location" {
  value = "australiasoutheast"
}
