# Two app servers in two zones behind an internal load balancer.

locals {
  # Server number => availability zone.
  servers = { "1" = "1", "2" = "2" }

  load_balancer_ip = "10.20.1.10"
}

# Shared by both servers: signs in to the database.
resource "azurerm_user_assigned_identity" "server" {
  name                = "id-${var.product}-server"
  resource_group_name = local.resource_group_name
  location            = var.location
  tags                = local.tags
}

# Azure requires a key for Linux sign-in. Nobody uses it: there is no inbound access, admins use `az vm run-command`.
resource "tls_private_key" "admin" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

# Outbound only, see the network security group in network.tf.
resource "azurerm_public_ip" "server" {
  for_each            = local.servers
  name                = "pip-${var.product}-${each.key}"
  resource_group_name = local.resource_group_name
  location            = var.location
  sku                 = "Standard"
  allocation_method   = "Static"
  zones               = [each.value]
  tags                = local.tags
}

resource "azurerm_network_interface" "server" {
  for_each            = local.servers
  name                = "nic-${var.product}-${each.key}"
  resource_group_name = local.resource_group_name
  location            = var.location
  tags                = local.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.server[each.key].id
  }
}

resource "azurerm_linux_virtual_machine" "server" {
  for_each              = local.servers
  name                  = "vm-${var.product}-${each.key}"
  resource_group_name   = local.resource_group_name
  location              = var.location
  zone                  = each.value
  size                  = var.server_size
  admin_username        = "azureuser"
  network_interface_ids = [azurerm_network_interface.server[each.key].id]
  tags                  = local.tags

  disable_password_authentication = true
  admin_ssh_key {
    username   = "azureuser"
    public_key = tls_private_key.admin.public_key_openssh
  }

  os_disk {
    name                 = "osdisk-${var.product}-${each.key}"
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = 32
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server-arm64" # D2pls_v6 is Arm-based
    version   = "latest"
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.server.id]
  }

  # Installs the app. Changing the app or these settings replaces the servers.
  custom_data = base64encode(templatefile("${path.module}/cloud-init.yaml.tftpl", {
    inventory_py = base64encode(file("${path.module}/src/server/inventory.py"))
    app_py       = base64encode(file("${path.module}/src/server/app.py"))
    db_host      = azurerm_postgresql_flexible_server.main.fqdn
    db_name      = azurerm_postgresql_flexible_server_database.inventory.name
    db_user      = azurerm_user_assigned_identity.server.name
    client_id    = azurerm_user_assigned_identity.server.client_id
  }))

  boot_diagnostics {}

  # The app signs in to the database as soon as it starts.
  depends_on = [azurerm_postgresql_flexible_server_active_directory_administrator.server]
}

resource "azurerm_managed_disk" "spare" {
  name                 = "disk-${var.product}-spare"
  resource_group_name  = local.resource_group_name
  location             = var.location
  zone                 = "1"
  storage_account_type = "StandardSSD_LRS"
  create_option        = "Empty"
  disk_size_gb         = 32
  tags                 = local.tags
}

# Internal only: reachable from inside the virtual network.
resource "azurerm_lb" "app" {
  name                = "lbi-${var.product}"
  resource_group_name = local.resource_group_name
  location            = var.location
  sku                 = "Standard"
  tags                = local.tags

  frontend_ip_configuration {
    name                          = "internal"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Static"
    private_ip_address            = local.load_balancer_ip
    zones                         = ["1", "2", "3"]
  }
}

resource "azurerm_lb_backend_address_pool" "app" {
  name            = "app-servers"
  loadbalancer_id = azurerm_lb.app.id
}

resource "azurerm_network_interface_backend_address_pool_association" "server" {
  for_each                = local.servers
  network_interface_id    = azurerm_network_interface.server[each.key].id
  ip_configuration_name   = "primary"
  backend_address_pool_id = azurerm_lb_backend_address_pool.app.id
}

resource "azurerm_lb_probe" "health" {
  name            = "health"
  loadbalancer_id = azurerm_lb.app.id
  protocol        = "Http"
  port            = 8080
  request_path    = "/health"
}

resource "azurerm_lb_rule" "http" {
  name                           = "http"
  loadbalancer_id                = azurerm_lb.app.id
  frontend_ip_configuration_name = "internal"
  protocol                       = "Tcp"
  frontend_port                  = 80
  backend_port                   = 8080
  backend_address_pool_ids       = [azurerm_lb_backend_address_pool.app.id]
  probe_id                       = azurerm_lb_probe.health.id
}
