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
  description = "Forward the HTTPS dashboard (Tasks #8, #10) to https://localhost:8443 on your computer (keep it running)."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} -N -L 8443:127.0.0.1:8443 ${var.admin_username}@${azurerm_public_ip.app.ip_address}"
}

output "ca_certificate_command" {
  description = "Save the project CA certificate, to trust https://localhost:8443 in the browser (Task #10)."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} ${var.admin_username}@${azurerm_public_ip.app.ip_address} 'cat /opt/designspace/infrastructure/mqtt/secrets/ca.crt' > designspace-ca.crt"
}

output "api_token_command" {
  description = "Print the Task #6 API key; the dashboard exchanges it for a JWT (Task #10)."
  value       = "ssh -i ${local_sensitive_file.private_key.filename} ${var.admin_username}@${azurerm_public_ip.app.ip_address} 'sudo cat /opt/designspace/services/api/secrets/token'"
}
