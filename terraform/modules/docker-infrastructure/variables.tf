variable "project_name" {
  type        = string
  description = "Explicitly approved Terraform project namespace."

  validation {
    condition     = contains(["infrapulse-terraform", "infrapulse-terraform-ci"], var.project_name)
    error_message = "project_name must be an approved Stage 16 namespace (infrapulse-terraform or infrapulse-terraform-ci)."
  }
}

variable "environment" {
  type        = string
  description = "Target environment name (local or ci)."

  validation {
    condition     = contains(["local", "ci"], var.environment)
    error_message = "environment must be either 'local' or 'ci'."
  }
}

variable "network_name" {
  type        = string
  description = "Dedicated Docker bridge network name."

  validation {
    condition     = can(regex("^infrapulse-terraform(-ci)?_net$", var.network_name))
    error_message = "network_name must match ^infrapulse-terraform(-ci)?_net$."
  }
}

variable "volume_names" {
  type = object({
    postgres     = string
    prometheus   = string
    grafana      = string
    alertmanager = string
  })
  description = "Dedicated named Docker volumes owned by Terraform."

  validation {
    condition = (
      can(regex("^infrapulse-terraform(-ci)?_postgres_data$", var.volume_names.postgres)) &&
      can(regex("^infrapulse-terraform(-ci)?_prometheus_data$", var.volume_names.prometheus)) &&
      can(regex("^infrapulse-terraform(-ci)?_grafana_data$", var.volume_names.grafana)) &&
      can(regex("^infrapulse-terraform(-ci)?_alertmanager_data$", var.volume_names.alertmanager))
    )
    error_message = "Each volume name must belong strictly to the approved infrapulse-terraform(-ci) namespace."
  }
}

variable "extra_labels" {
  type        = map(string)
  default     = {}
  description = "Optional additional non-reserved Docker resource labels."

  validation {
    condition = alltrue([
      for k, v in var.extra_labels :
      !contains(["managed_by", "project", "environment", "stage"], k) &&
      can(regex("^[a-z0-9._-]+$", k)) &&
      length(trimspace(v)) > 0
    ])
    error_message = "extra_labels cannot override reserved ownership keys and must use valid non-empty values."
  }
}
