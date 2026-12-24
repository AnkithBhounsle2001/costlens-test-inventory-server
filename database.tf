# The inventory database: PostgreSQL Flexible Server, reachable only inside the virtual network.
# No passwords: the app servers sign in with their managed identity's Microsoft Entra token.

resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "psql-${var.product}-${local.suffix}"
  resource_group_name           = local.resource_group_name
  location                      = var.location
  version                       = "16"
  sku_name                      = "B_Standard_B1ms"
  storage_mb                    = 32768
  storage_tier                  = "P4"
  backup_retention_days         = 7
  geo_redundant_backup_enabled  = false
  delegated_subnet_id           = azurerm_subnet.db.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false
  tags                          = local.tags

  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = data.azurerm_client_config.current.tenant_id
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]

  # Azure picks the zone, because a fixed zone can be out of capacity for this size. Keep whatever it picked.
  lifecycle {
    ignore_changes = [zone]
  }
}

resource "azurerm_postgresql_flexible_server_database" "inventory" {
  name      = "inventory"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# The app servers' identity administers the database. That's broader than the app needs, but it needs no password and
# no setup step inside the private database. A separate least-privilege role would need both.
resource "azurerm_postgresql_flexible_server_active_directory_administrator" "server" {
  server_name         = azurerm_postgresql_flexible_server.main.name
  resource_group_name = local.resource_group_name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  object_id           = azurerm_user_assigned_identity.server.principal_id
  principal_name      = azurerm_user_assigned_identity.server.name
  principal_type      = "ServicePrincipal"
}
