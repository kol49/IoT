output "resource_group_name" {
  description = "Resource group that holds every DesignSpace resource."
  value       = azurerm_resource_group.rg.name
}

output "public_ip_address" {
  description = "Public IP of the VM (SSH only)."
  value       = azurerm_public_ip.app.ip_address
}

output "ssh_command" {
  description = "Connect to the VM."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} ${var.admin_username}@${azurerm_public_ip.app.ip_address}"
}

output "setup_status_command" {
  description = "Show the first-boot provisioning status (READY when the stack is running)."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} ${var.admin_username}@${azurerm_public_ip.app.ip_address} 'cat /var/lib/designspace/status /var/lib/designspace/checks.txt'"
}

output "dashboard_tunnel_command" {
  description = "Forward the Task #8 dashboard to http://localhost:8080 on your computer (keep it running)."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} -N -L 8080:127.0.0.1:8080 ${var.admin_username}@${azurerm_public_ip.app.ip_address}"
}

output "api_token_command" {
  description = "Print the Task #6 API token to paste into the dashboard."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} ${var.admin_username}@${azurerm_public_ip.app.ip_address} 'sudo cat /opt/designspace/services/api/secrets/token'"
}
