# SSH key pair for the VM, as in course exercise 14.
# The private key is saved next to the configuration (ignored by Git) and is also kept in the Terraform state.
resource "tls_private_key" "ssh" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "local_sensitive_file" "private_key" {
  content         = tls_private_key.ssh.private_key_openssh
  filename        = "${path.module}/ssh-key.pem"
  file_permission = "0600"
}
