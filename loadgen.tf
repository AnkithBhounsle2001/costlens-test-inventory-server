# The load generator: a function app on the Flex Consumption plan, joined to the virtual network so it can reach the
# internal load balancer. Its code is uploaded after `terraform apply`, see README.md.

resource "azurerm_service_plan" "loadgen" {
  name                = "asp-${var.product}-loadgen"
  resource_group_name = local.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.tags
}

resource "azurerm_function_app_flex_consumption" "loadgen" {
  name                = "func-${var.product}-loadgen-${local.suffix}"
  resource_group_name = local.resource_group_name
  location            = var.location
  service_plan_id     = azurerm_service_plan.loadgen.id

  runtime_name           = "python"
  runtime_version        = "3.12"
  instance_memory_in_mb  = 512
  maximum_instance_count = 1
  https_only             = true

  virtual_network_subnet_id = azurerm_subnet.func.id

  # Code package. Signing in to storage with a managed identity would need a role assignment, which Contributor can't make.
  storage_container_type      = "blobContainer"
  storage_container_endpoint  = "${azurerm_storage_account.functions.primary_blob_endpoint}${azurerm_storage_container.loadgen.name}"
  storage_authentication_type = "StorageAccountConnectionString"
  storage_access_key          = azurerm_storage_account.functions.primary_access_key

  app_settings = {
    API_URL         = local.api_url
    TRAFFIC_ENABLED = tostring(var.traffic_enabled)
  }
  tags = local.tags

  site_config {
    application_insights_connection_string = azurerm_application_insights.main.connection_string
  }
}

locals {
  api_url = "http://${local.load_balancer_ip}"
}
