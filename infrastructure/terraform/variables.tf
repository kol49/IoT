variable "location" {
  type        = string
  default     = "westeurope"
  description = "Azure region. West Europe matches the Task #7 cost estimate; use a region your subscription's policy allows."
}

variable "name_prefix" {
  type        = string
  default     = "designspace"
  description = "Prefix for resource names. A random suffix keeps names unique in the subscription."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.name_prefix))
    error_message = "Use 3-21 lowercase letters, digits or hyphens, starting with a letter."
  }
}

variable "vm_size" {
  type        = string
  default     = "Standard_B2s"
  description = "VM size for the whole DesignSpace stack. Standard_B2s (2 vCPU, 4 GiB) suits a course demo; Task #7 budgets Standard_D2as_v5 for the application tier."
}

variable "os_disk_size_gb" {
  type        = number
  default     = 64
  description = "OS disk size. Docker images, the PostgreSQL volume and logs are stored on it."

  validation {
    condition     = var.os_disk_size_gb >= 32 && var.os_disk_size_gb <= 1024
    error_message = "Use 32-1024 GiB."
  }
}

variable "admin_username" {
  type        = string
  default     = "azureadmin"
  description = "Administrator account on the VM (SSH key login only)."
}

variable "ssh_allowed_cidrs" {
  type        = list(string)
  description = "Public IP ranges allowed to connect over SSH, e.g. [\"203.0.113.10/32\"]. Nothing else is reachable from the internet."

  validation {
    condition     = length(var.ssh_allowed_cidrs) > 0 && alltrue([for c in var.ssh_allowed_cidrs : can(cidrhost(c, 0)) && c != "0.0.0.0/0"])
    error_message = "Give at least one valid CIDR such as 203.0.113.10/32. 0.0.0.0/0 is not allowed."
  }
}

variable "repository_url" {
  type        = string
  default     = "https://github.com/kol49/IoT.git"
  description = "Git repository with the DesignSpace project, cloned on the VM."
}

variable "repository_ref" {
  type        = string
  default     = "main"
  description = "Branch or tag to deploy."
}

variable "simulator_scenario" {
  type        = string
  default     = "normal"
  description = "Task #4 simulator scenario started on the VM: normal, dim, warm or dropout. Use \"none\" to start no simulator."

  validation {
    condition     = contains(["normal", "dim", "warm", "dropout", "none"], var.simulator_scenario)
    error_message = "Use normal, dim, warm, dropout or none."
  }
}

variable "tags" {
  type        = map(string)
  default     = { project = "designspace", course = "iot-cloud-computing", task = "9-iac" }
  description = "Tags applied to every resource."
}
