variable "docker_host" {
  type        = string
  default     = "unix:///var/run/docker.sock"
  description = "Local Docker Unix socket endpoint. Remote/TCP endpoints are forbidden."

  validation {
    condition     = var.docker_host == "unix:///var/run/docker.sock"
    error_message = "docker_host must be unix:///var/run/docker.sock; remote or TCP endpoints are rejected."
  }
}

variable "project_name" {
  type        = string
  default     = "infrapulse-terraform"
  description = "Approved Stage 16 Terraform resource namespace."

  validation {
    condition     = contains(["infrapulse-terraform", "infrapulse-terraform-ci"], var.project_name)
    error_message = "project_name must be infrapulse-terraform or infrapulse-terraform-ci."
  }
}

variable "environment" {
  type        = string
  default     = "local"
  description = "Environment identifier (local or ci)."

  validation {
    condition     = contains(["local", "ci"], var.environment)
    error_message = "environment must be either 'local' or 'ci'."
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
