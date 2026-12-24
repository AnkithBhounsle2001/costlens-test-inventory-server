# Checks the mandatory tags and the network lock-down. Azure is mocked, so no subscription is needed.
mock_provider "azurerm" {
  override_during = plan

  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "11111111-1111-1111-1111-111111111111"
    }
  }

  mock_data "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg"
    }
  }

  mock_resource "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg"
    }
  }

  mock_resource "azurerm_storage_account" {
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/st"
      primary_blob_endpoint = "https://st.example/"
    }
  }

  mock_resource "azurerm_log_analytics_workspace" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/log"
    }
  }

  mock_resource "azurerm_service_plan" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Web/serverFarms/asp"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id"
      client_id    = "33333333-3333-3333-3333-333333333333"
      principal_id = "44444444-4444-4444-4444-444444444444"
    }
  }

  mock_resource "azurerm_virtual_network" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet"
    }
  }

  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet/subnets/app"
    }
  }

  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkSecurityGroups/nsg"
    }
  }

  mock_resource "azurerm_public_ip" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/publicIPAddresses/pip"
    }
  }

  mock_resource "azurerm_network_interface" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkInterfaces/nic"
    }
  }

  mock_resource "azurerm_lb" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/loadBalancers/lb"
    }
  }

  mock_resource "azurerm_lb_backend_address_pool" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/loadBalancers/lb/backendAddressPools/pool"
    }
  }

  mock_resource "azurerm_lb_probe" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/loadBalancers/lb/probes/health"
    }
  }

  mock_resource "azurerm_private_dns_zone" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/privateDnsZones/zone.postgres.database.azure.com"
    }
  }

  mock_resource "azurerm_postgresql_flexible_server" {
    defaults = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql"
      fqdn = "psql.example"
    }
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  budget_email    = "someone@example.com"
}

run "all_mandatory_tags_are_set" {
  command = plan

  assert {
    condition = toset(keys(output.tags)) == toset([
      "env", "owner", "product", "cost-center", "backup", "managed-by", "auto-stop", "expiration-date"
    ])
    error_message = "The set of mandatory tags changed."
  }

  assert {
    condition     = alltrue([for value in values(output.tags) : length(value) > 0])
    error_message = "A mandatory tag is empty."
  }

  assert {
    condition = alltrue([for tags in concat(
      [
        azurerm_resource_group.main[0].tags,
        azurerm_storage_account.functions.tags,
        azurerm_log_analytics_workspace.main.tags,
        azurerm_application_insights.main.tags,
        azurerm_virtual_network.main.tags,
        azurerm_network_security_group.app.tags,
        azurerm_private_dns_zone.postgres.tags,
        azurerm_private_dns_zone_virtual_network_link.postgres.tags,
        azurerm_postgresql_flexible_server.main.tags,
        azurerm_user_assigned_identity.server.tags,
        azurerm_managed_disk.spare.tags,
        azurerm_lb.app.tags,
        azurerm_service_plan.loadgen.tags,
        azurerm_function_app_flex_consumption.loadgen.tags,
      ],
      [for r in azurerm_public_ip.server : r.tags],
      [for r in azurerm_network_interface.server : r.tags],
      [for r in azurerm_linux_virtual_machine.server : r.tags],
    ) : tomap(tags) == tomap(output.tags)])
    error_message = "A resource is missing the mandatory tags."
  }
}

run "nothing_is_reachable_from_the_internet" {
  command = plan

  assert {
    condition = length([for rule in azurerm_network_security_group.app.security_rule : rule
    if rule.direction == "Inbound" && rule.access == "Allow" && contains(["*", "Internet", "0.0.0.0/0"], rule.source_address_prefix)]) == 0
    error_message = "The network security group lets internet traffic in."
  }

  assert {
    condition = length([for rule in azurerm_network_security_group.app.security_rule : rule
    if rule.direction == "Inbound" && rule.access == "Deny" && rule.source_address_prefix == "Internet"]) == 1
    error_message = "The explicit deny for internet traffic is missing."
  }

  assert {
    condition     = azurerm_subnet_network_security_group_association.app.subnet_id == azurerm_subnet.app.id
    error_message = "The network security group isn't on the app subnet."
  }

  assert {
    condition     = azurerm_lb.app.frontend_ip_configuration[0].private_ip_address == "10.20.1.10" && azurerm_lb.app.frontend_ip_configuration[0].public_ip_address_id == null
    error_message = "The load balancer isn't internal."
  }

  assert {
    condition     = !azurerm_postgresql_flexible_server.main.public_network_access_enabled
    error_message = "The database has a public endpoint."
  }

  assert {
    condition     = !azurerm_postgresql_flexible_server.main.authentication[0].password_auth_enabled && azurerm_postgresql_flexible_server.main.authentication[0].active_directory_auth_enabled
    error_message = "The database accepts passwords."
  }

  assert {
    condition     = alltrue([for vm in azurerm_linux_virtual_machine.server : vm.disable_password_authentication])
    error_message = "A server accepts passwords."
  }
}

run "servers_are_in_two_zones_behind_the_load_balancer" {
  command = plan

  assert {
    condition     = length(toset([for vm in azurerm_linux_virtual_machine.server : vm.zone])) == 2
    error_message = "The servers aren't in two different zones."
  }

  assert {
    condition     = length(azurerm_network_interface_backend_address_pool_association.server) == 2
    error_message = "Not every server is behind the load balancer."
  }

  assert {
    condition     = azurerm_function_app_flex_consumption.loadgen.app_settings["API_URL"] == "http://10.20.1.10"
    error_message = "The load generator doesn't call the load balancer."
  }

  assert {
    condition     = azurerm_function_app_flex_consumption.loadgen.virtual_network_subnet_id == azurerm_subnet.func.id
    error_message = "The load generator can't reach the virtual network."
  }
}

run "traffic_can_be_stopped" {
  command = plan

  variables {
    traffic_enabled = false
  }

  assert {
    condition     = azurerm_function_app_flex_consumption.loadgen.app_settings["TRAFFIC_ENABLED"] == "false"
    error_message = "The load generator still runs."
  }
}

run "existing_resource_group_can_be_used" {
  command = plan

  variables {
    create_resource_group = false
  }

  assert {
    condition     = length(azurerm_resource_group.main) == 0
    error_message = "A resource group is still created."
  }
}

run "unknown_env_is_refused" {
  command = plan

  variables {
    env = "test"
  }

  expect_failures = [var.env]
}

run "bad_subscription_is_refused" {
  command = plan

  variables {
    subscription_id = "my-subscription"
  }

  expect_failures = [var.subscription_id]
}

run "bad_expiration_date_is_refused" {
  command = plan

  variables {
    expiration_date = "2027-02-30"
  }

  expect_failures = [var.expiration_date]
}
