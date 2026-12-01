# InfraPulse Terraform Infrastructure as Code (Stage 16)

This directory contains the Terraform provisioning layer for **InfraPulse**, demonstrating HCL, providers, child/root modules, typed variables, outputs, local state management, dependency lock files, plan validation, drift detection, Ansible output-contract integration, and guarded destruction.

---

## 1. Verified Installation

Install Terraform `1.17.2` into `~/.local/bin/terraform` inside Ubuntu WSL2 using official HashiCorp releases with PGP fingerprint (`C874011F0AB405110D02105534365D9472D7468F`), `.sig` signature, and SHA-256 verification (no `sudo` required):

```bash
VER="1.17.2"
WORK="$(mktemp -d)"
export GNUPGHOME="${WORK}/gnupg"
mkdir -p "${GNUPGHOME}" "${HOME}/.local/bin"
chmod 700 "${GNUPGHOME}"

curl -fsSL -o "${WORK}/hashicorp.asc" https://www.hashicorp.com/.well-known/pgp-key.txt
gpg --batch --import "${WORK}/hashicorp.asc"
gpg --with-colons --fingerprint | awk -F: '/^fpr:/ {print $10}' | grep -qx "C874011F0AB405110D02105534365D9472D7468F"

curl -fsSL -o "${WORK}/terraform_${VER}_linux_amd64.zip" "https://releases.hashicorp.com/terraform/${VER}/terraform_${VER}_linux_amd64.zip"
curl -fsSL -o "${WORK}/terraform_${VER}_SHA256SUMS" "https://releases.hashicorp.com/terraform/${VER}/terraform_${VER}_SHA256SUMS"
curl -fsSL -o "${WORK}/terraform_${VER}_SHA256SUMS.sig" "https://releases.hashicorp.com/terraform/${VER}/terraform_${VER}_SHA256SUMS.sig"

gpg --batch --verify "${WORK}/terraform_${VER}_SHA256SUMS.sig" "${WORK}/terraform_${VER}_SHA256SUMS"
(cd "${WORK}" && sha256sum -c --ignore-missing "terraform_${VER}_SHA256SUMS")
python3 -c "import zipfile; zipfile.ZipFile('${WORK}/terraform_${VER}_linux_amd64.zip').extract('terraform', '${HOME}/.local/bin')"
chmod 755 "${HOME}/.local/bin/terraform"
rm -rf "${WORK}"
terraform version
```

---

## 2. Architecture, Modules, and Resource Ownership

- **Root module** (`environments/local/`): Configures the `local` backend, `kreuzwerker/docker` (`= 4.7.0`) provider on `unix:///var/run/docker.sock`, typed input variables, and outputs (`ansible_contract`).
- **Child module** (`modules/docker-infrastructure/`): Provisions:
  - `docker_network.this` (`infrapulse-terraform_net`, `bridge` driver)
  - `docker_volume.this["postgres" | "prometheus" | "grafana" | "alertmanager"]` (`infrapulse-terraform_*_data`)
  - Ownership labels (`managed_by = "terraform"`, `project`, `environment`, `stage = "16"`).
- **Strict isolation**: Only `infrapulse-terraform` and `infrapulse-terraform-ci` are permitted. Development (`infrapulse`), Stage 14 (`infrapulse-staging`), and Stage 15 (`infrapulse-ansible`) remain owned by their respective Compose/Ansible/deploy.sh lifecycles.

---

## 3. State, Locking, and Dependency Lock File

- **Local backend**: State lives outside the Git working tree at `~/.local/share/infrapulse-terraform/terraform.tfstate` (`0700` directory).
- **State locking**: Terraform locks the local state file automatically during `plan`/`apply`/`destroy`.
- **Single-workstation limitation**: Local state is not shared across team members or CI runners; cloud deployments migrate to a remote backend (e.g., S3/GCS with locking).
- **Provider lock file**: `environments/local/.terraform.lock.hcl` is committed to Git. Always initialize with `terraform init -lockfile=readonly`.

---

## 4. Plan Review, Apply, and Drift Detection

Run from a Linux-native synchronized working directory (`~/src/infrapulse-tf-sync/terraform/environments/local`):

```bash
mkdir -p ~/.local/share/infrapulse-terraform
chmod 700 ~/.local/share/infrapulse-terraform

terraform fmt -check -recursive ../../
terraform init -lockfile=readonly -backend-config="path=$HOME/.local/share/infrapulse-terraform/terraform.tfstate"
terraform validate
terraform test

# Generate and validate saved plan BEFORE applying
terraform plan -out=/tmp/infrapulse-tf.plan
python3 ../../tests/validate_plan.py \
  --workdir . \
  --plan-file /tmp/infrapulse-tf.plan \
  --mode initial \
  --project-name infrapulse-terraform \
  --environment local \
  --check-live-collisions

# Apply ONLY the reviewed saved plan
terraform apply /tmp/infrapulse-tf.plan

# Confirm no-change plan (exit code 0)
terraform plan -detailed-exitcode
```

### Drift Detection

```bash
# Remove only the unused Terraform-owned network
docker network rm infrapulse-terraform_net

# Plan detects drift (exit code 2)
terraform plan -detailed-exitcode -out=/tmp/infrapulse-tf-drift.plan
python3 ../../tests/validate_plan.py --workdir . --plan-file /tmp/infrapulse-tf-drift.plan --mode drift-recovery --project-name infrapulse-terraform --environment local

# Apply reviewed recovery plan and re-verify exit code 0
terraform apply /tmp/infrapulse-tf-drift.plan
terraform plan -detailed-exitcode
```

---

## 5. Ansible Integration (Output Contract)

This demonstrates **output-contract integration** (read-only verification of Terraform-owned infrastructure), not full application deployment on Terraform-managed resources:

```bash
terraform output -json ansible_contract > /tmp/infrapulse-tf-contract.json
cd ~/src/infrapulse-tf-sync/ansible
ansible-playbook -i inventories/local/hosts.yml playbooks/verify_terraform_contract.yml
```

---

## 6. Safe Destroy

Never use `docker system prune`, `docker volume prune`, `terraform state rm`, or unreviewed `terraform destroy -auto-approve`. Use `tests/safe_destroy.py`:

```bash
cd ~/src/infrapulse-tf-sync/terraform/environments/local
python3 ../../tests/safe_destroy.py \
  --workdir . \
  --project-name infrapulse-terraform \
  --environment local \
  --destroy-plan /tmp/infrapulse-tf-destroy.plan \
  --validator-script ../../tests/validate_plan.py \
  --confirm-volume-destroy \
  --apply
```

`safe_destroy.py` verifies `environment_identity`, inspects **all** running and stopped containers for network/mount references, generates a saved destroy plan, validates it with `validate_plan.py --mode destroy`, and applies only the reviewed destroy plan.

---

## 7. WSL2 Limitations & Future Cloud Migration

- **WSL2**: Docker Desktop supplies `unix:///var/run/docker.sock`. Do not expose TCP `2375` or install a second `dockerd`.
- **Remaining operational boundaries**:
  - Docker does not provide an atomic resource reservation lock between preflight checks and `terraform apply`; external Docker clients can race with safety checks.
  - Named Docker volumes lack immutable IDs comparable to network IDs, so labels alone do not prove historical ownership.
  - The local backend is single-workstation only and assumes a trusted local operator.
  - Ansible integration (`verify_terraform_contract.yml`) is read-only output-contract verification, not full application deployment on Terraform-managed resources.
- **Cloud migration**: Replace `kreuzwerker/docker` with cloud provider resources (e.g., AWS/GCP VPC, managed PostgreSQL, object storage) and migrate `backend "local"` to a remote encrypted state backend with locking.
