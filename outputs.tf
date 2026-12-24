output "api_url" {
  description = "The internal load balancer's address, reachable only inside the virtual network."
  value       = local.api_url
}

output "resource_group" {
  value = local.resource_group_name
}

output "function_apps" {
  description = "Function app names, used when uploading code."
  value       = { loadgen = azurerm_function_app_flex_consumption.loadgen.name }
}

output "servers" {
  description = "App server names, for `az vm run-command`."
  value       = [for vm in azurerm_linux_virtual_machine.server : vm.name]
}

output "database_host" {
  value = azurerm_postgresql_flexible_server.main.fqdn
}

output "tags" {
  value = local.tags
}
