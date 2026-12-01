module "docker_infrastructure" {
  source = "../../modules/docker-infrastructure"

  project_name = var.project_name
  environment  = var.environment
  network_name = "${var.project_name}_net"
  volume_names = {
    postgres     = "${var.project_name}_postgres_data"
    prometheus   = "${var.project_name}_prometheus_data"
    grafana      = "${var.project_name}_grafana_data"
    alertmanager = "${var.project_name}_alertmanager_data"
  }
  extra_labels = var.extra_labels
}
