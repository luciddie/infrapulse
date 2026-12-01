output "network_id" {
  description = "ID of the Terraform-managed Docker bridge network."
  value       = docker_network.this.id
}

output "network_name" {
  description = "Name of the Terraform-managed Docker bridge network."
  value       = docker_network.this.name
}

output "volume_names" {
  description = "Map of component keys to Terraform-managed Docker volume names."
  value       = { for k, v in docker_volume.this : k => v.name }
}

output "volume_mountpoints" {
  description = "Map of component keys to Docker volume mountpoints."
  value       = { for k, v in docker_volume.this : k => v.mountpoint }
}

output "ownership_labels" {
  description = "Ownership metadata labels applied to all Terraform-managed resources."
  value       = local.ownership_labels
}
