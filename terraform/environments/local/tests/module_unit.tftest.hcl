mock_provider "docker" {}

run "valid_local_plan_and_outputs" {
  command = plan

  assert {
    condition     = output.environment_identity == "infrapulse-terraform:local"
    error_message = "Unexpected environment_identity output."
  }

  assert {
    condition     = output.network_name == "infrapulse-terraform_net"
    error_message = "Unexpected network_name output."
  }

  assert {
    condition     = output.volume_names.postgres == "infrapulse-terraform_postgres_data"
    error_message = "Unexpected postgres volume name."
  }

  assert {
    condition     = output.ownership_labels["managed_by"] == "terraform"
    error_message = "Missing managed_by=terraform ownership label."
  }

  assert {
    condition     = output.ansible_contract.schema_version == "1.0"
    error_message = "Unexpected ansible_contract schema_version."
  }
}

run "reject_protected_dev_project" {
  command = plan

  variables {
    project_name = "infrapulse"
  }

  expect_failures = [
    var.project_name,
  ]
}

run "reject_protected_staging_project" {
  command = plan

  variables {
    project_name = "infrapulse-staging"
  }

  expect_failures = [
    var.project_name,
  ]
}

run "reject_protected_ansible_project" {
  command = plan

  variables {
    project_name = "infrapulse-ansible"
  }

  expect_failures = [
    var.project_name,
  ]
}

run "reject_remote_docker_endpoint" {
  command = plan

  variables {
    docker_host = "tcp://192.0.2.50:2375"
  }

  expect_failures = [
    var.docker_host,
  ]
}

run "reject_invalid_environment" {
  command = plan

  variables {
    environment = "production"
  }

  expect_failures = [
    var.environment,
  ]
}

run "reject_reserved_label_override" {
  command = plan

  variables {
    extra_labels = {
      managed_by = "manual"
    }
  }

  expect_failures = [
    var.extra_labels,
  ]
}
