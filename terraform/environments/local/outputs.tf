output "environment_identity" {
  description = "Unique Stage 16 environment identity."
  value       = "${var.project_name}:${var.environment}"
}

output "network_id" {
  description = "ID of the Terraform-managed Docker bridge network."
  value       = module.docker_infrastructure.network_id
}

output "network_name" {
  description = "Name of the Terraform-managed Docker bridge network."
  value       = module.docker_infrastructure.network_name
}

output "volume_names" {
  description = "Map of component keys to Terraform-managed Docker volume names."
  value       = module.docker_infrastructure.volume_names
}

output "ownership_labels" {
  description = "Ownership metadata labels applied to all Terraform-managed resources."
  value       = module.docker_infrastructure.ownership_labels
}

output "ansible_contract" {
  description = "Non-sensitive resource contract consumed by Ansible for verification."
  value = {
    schema_version       = "1.0"
    environment_identity = "${var.project_name}:${var.environment}"
    project_name         = var.project_name
    environment          = var.environment
    docker_host          = var.docker_host
    network = {
      id   = module.docker_infrastructure.network_id
      name = module.docker_infrastructure.network_name
    }
    volumes          = module.docker_infrastructure.volume_names
    ownership_labels = module.docker_infrastructure.ownership_labels
  }
}
