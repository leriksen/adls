locals {
  # Entra object IDs referenced by ADLS path ACLs (see the adls_paths output).
  # Defined once here rather than repeated inline in every path's ACL block.
  platform_group_object_id = "00e67771-2882-40d1-a0c4-899f624ea97d"
  depths_group_object_id   = "0c5fa7ec-9422-4e96-b2e1-a06f85ab3029"
}
