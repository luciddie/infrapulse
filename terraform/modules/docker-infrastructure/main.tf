locals {
  ownership_labels = merge(var.extra_labels, {
    managed_by  = "terraform"
    project     = var.project_name
    environment = var.environment
    stage       = "16"
  })
}

resource "docker_network" "this" {
  name       = var.network_name
  driver     = "bridge"
  internal   = false
  attachable = false

  dynamic "labels" {
    for_each = local.ownership_labels
    content {
      label = labels.key
      value = labels.value
    }
  }

  lifecycle {
    precondition {
      condition     = var.network_name == "${var.project_name}_net"
      error_message = "network_name must equal <project_name>_net."
    }
  }
}

resource "docker_volume" "this" {
  for_each = {
    postgres     = var.volume_names.postgres
    prometheus   = var.volume_names.prometheus
    grafana      = var.volume_names.grafana
    alertmanager = var.volume_names.alertmanager
  }

  name   = each.value
  driver = "local"

  dynamic "labels" {
    for_each = local.ownership_labels
    content {
      label = labels.key
      value = labels.value
    }
  }

  lifecycle {
    precondition {
      condition     = each.value == "${var.project_name}_${each.key}_data"
      error_message = "Volume name must equal <project_name>_<component>_data."
    }
  }
}
