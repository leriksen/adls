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

output "platform_group_object_id" {
  value = local.platform_group_object_id
}

output "depths_group_object_id" {
  value = local.depths_group_object_id
}

output "adls_filesystems" {
  value = toset(
    [
      "staging",
      "forge",
    ]
  )
}

output "adls_paths" {
  value = {
    staging = toset(
      [
        {
          name = "raw",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            },
          ]
        },
        {
          name = "curated",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            },
          ]
        },
        {
          name = "reference",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            },
          ]
        },
      ]
    ),
    forge = toset(
      [
        {
          name = "cooked",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            }
          ]
        },
        {
          name = "adhoc",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            }
          ]
        },
        {
          name = "indirect",
          acl = [
            {
              scope       = "access",
              id          = local.platform_group_object_id,
              type        = "group",
              permissions = "rwx",
            }
          ]
        },
        {
          name = "into/the/depths",
          acl = [
            {
              scope       = "access",
              id          = local.depths_group_object_id,
              type        = "group",
              permissions = "rwx",
            }
          ]
        },
      ]
    ),
  }
}
