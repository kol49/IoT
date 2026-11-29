# DesignSpace on Azure: one Linux VM runs the Docker stack from Tasks #3-#8.
# Network layout follows course exercises 14 and 18; ports follow the Task #7 security notes.

resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

locals {
  name = "${var.name_prefix}-${random_string.suffix.result}"
}

resource "azurerm_resource_group" "rg" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = var.tags
}

resource "azurerm_virtual_network" "vnet" {
  name                = "vnet-${local.name}"
  address_space       = ["10.20.0.0/16"]
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  tags                = var.tags
}

resource "azurerm_subnet" "app" {
  name                 = "snet-app"
  resource_group_name  = azurerm_resource_group.rg.name
  virtual_network_name = azurerm_virtual_network.vnet.name
  address_prefixes     = ["10.20.1.0/24"]
}

# Static Standard public IP: SSH administration and explicit outbound access
# (package installs, Docker images, git clone), as budgeted in Task #7.
resource "azurerm_public_ip" "app" {
  name                = "pip-${local.name}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

# Only SSH from the listed addresses is allowed in. MQTT (8883/8884), PostgreSQL, the API (8000)
# and the HTTPS dashboard (8443) stay bound to the VM's loopback/internal Docker networks and are
# reached through an SSH tunnel, as in the Task #3, #5, #6 and #8 local setups.
resource "azurerm_network_security_group" "app" {
  name                = "nsg-${local.name}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  tags                = var.tags

  security_rule {
    name                       = "SSH-from-admin"
    priority                   = 1001
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefixes    = var.ssh_allowed_cidrs
    destination_address_prefix = "*"
  }
}

resource "azurerm_network_interface" "app" {
  name                = "nic-${local.name}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  tags                = var.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.app.id
  }
}

resource "azurerm_network_interface_security_group_association" "app" {
  network_interface_id      = azurerm_network_interface.app.id
  network_security_group_id = azurerm_network_security_group.app.id
}

resource "azurerm_linux_virtual_machine" "app" {
  name                  = "vm-${local.name}"
  computer_name         = "designspace"
  location              = azurerm_resource_group.rg.location
  resource_group_name   = azurerm_resource_group.rg.name
  network_interface_ids = [azurerm_network_interface.app.id]
  size                  = var.vm_size
  admin_username        = var.admin_username
  tags                  = var.tags

  admin_ssh_key {
    username   = var.admin_username
    public_key = tls_private_key.ssh.public_key_openssh
  }

  os_disk {
    name                 = "osdisk-${local.name}"
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = var.os_disk_size_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-26_04-lts"
    sku       = "server"
    version   = "latest"
  }

  # First-boot provisioning: Docker + the DesignSpace stack (see cloud-init.sh.tftpl).
  # Changing the script replaces the VM, because Azure applies custom_data only when the VM is created.
  custom_data = base64encode(templatefile("${path.module}/cloud-init.sh.tftpl", {
    admin_username     = var.admin_username
    repository_url     = var.repository_url
    repository_ref     = var.repository_ref
    simulator_scenario = var.simulator_scenario
  }))

  # Serial console log in an Azure-managed storage account, useful if the VM does not boot.
  boot_diagnostics {}

  depends_on = [azurerm_network_interface_security_group_association.app]
}
