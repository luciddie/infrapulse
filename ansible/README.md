# InfraPulse Ansible Infrastructure Management (Stage 15)

This directory contains the Ansible configuration management layer for **InfraPulse**. It prepares host prerequisites, configures an isolated deployment directory (`/opt/infrapulse-ansible`), validates the effective Docker Compose configuration, and orchestrates the Stage 13/14 deployment engine (`scripts/deploy/deploy.sh`) without duplicating release logic.

---

## Architecture Overview

- **Control node**: The machine running `ansible-playbook` (Ubuntu WSL2 in local development, or a GitHub-hosted Linux runner in CI).
- **Managed node**: Currently `localhost` via `ansible_connection: local` (Ubuntu WSL2). An educational remote SSH inventory (`inventories/example/`) illustrates future multi-host Linux targets.
- **Separation of concerns**:
  - **Ansible** manages directories, ownership, permissions, `.env`, `compose.yml`, monitoring configs, and pre-flight validation.
  - **`scripts/deploy/deploy.sh`** owns immutable GHCR digest verification (`gh attestation verify`), `flock` deploy locking, `pg_dump` backups, Alembic migrations, health/Prometheus checks, and automatic rollback.
  - Configuration changes do **not** implicitly restart running application containers. To roll out a new release or apply runtime env changes, run `deploy.yml` with explicit opt-in (`infrapulse_deploy_enabled=true`).

---

## 1. Installation & Virtual Environment Activation

Create an isolated Linux-native Python virtual environment inside Ubuntu WSL2 (never install into Windows Python or Ubuntu system Python):

```bash
sudo apt-get update && sudo apt-get install -y python3-venv
python3 -m venv ~/.venvs/infrapulse-ansible
source ~/.venvs/infrapulse-ansible/bin/activate
python -m pip install --upgrade pip
pip install -r ansible/requirements.txt
pip check
```

Verify the loaded `ansible.cfg` and `roles_path` from a Linux-native synchronized working directory (avoid running Ansible directly from world-writable `/mnt/c`):

```bash
ansible --version
```

---

## 2. Inventory and Variables

- **`inventories/local/hosts.yml`**: Local WSL2 target (`localhost`, `ansible_connection: local`).
- **`inventories/local/group_vars/all.yml`**: Non-secret defaults:
  - `infrapulse_deploy_root: /opt/infrapulse-ansible`
  - `infrapulse_compose_project: infrapulse-ansible`
  - Loopback-only ports: `28000` (FastAPI), `25432` (PostgreSQL), `29090` (Prometheus), `23000` (Grafana), `29093` (Alertmanager)
  - `infrapulse_deploy_enabled: false` (explicit opt-in required for deployments)
- **`examples/vault.example.yml`**: Fictional example template (kept outside `group_vars` so it is never auto-loaded).
- **`inventories/example/`**: Fictional RFC 5737 (`192.0.2.x`) SSH inventory for future Linux servers.

---

## 3. Roles and Playbooks

| Role | Responsibility |
| --- | --- |
| `common` | Verifies required Linux CLI utilities (`bash`, `timeout`, `flock`, `curl`, `python3`, `sha256sum`, `awk`). |
| `docker` | Detects WSL2 vs conventional Linux; validates Docker Desktop daemon and Compose v2 without installing a second `dockerd`. |
| `github_cli` | Validates `gh` CLI and `gh attestation verify` flags (`--repo`, `--signer-workflow`, `--source-ref`, `--source-digest`, `--predicate-type`, `--format`) and non-secret auth status. |
| `infrapulse` | Configures `/opt/infrapulse-ansible`, templates `.env` and `compose.yml`, runs `tests/validate_compose.py`, invokes `deploy.sh`, and probes `/health`, `/ready`, `/metrics`, Prometheus, Grafana, and Alertmanager. |

| Playbook | Purpose |
| --- | --- |
| `playbooks/bootstrap.yml` | Runs `common`, `docker`, and `github_cli` prerequisite checks. |
| `playbooks/configure.yml` | Configures `/opt/infrapulse-ansible` and validates effective Compose config. |
| `playbooks/deploy.yml` | Deploys an immutable GHCR digest via `deploy.sh` (requires `infrapulse_deploy_enabled=true`). |
| `playbooks/validate.yml` | Runs read-only health, database, Prometheus, Grafana, and Alertmanager assertions. |
| `playbooks/site.yml` | End-to-end entrypoint importing `bootstrap`, `configure`, and (when opted in) `deploy` + `validate`. |

---

## 4. Jinja2 Templates

- `roles/infrapulse/templates/env.j2`: Renders `/opt/infrapulse-ansible/.env` (`0600`, `no_log: true`, `diff: false`).
- `roles/infrapulse/templates/compose.ansible.yml.j2`: Renders `/opt/infrapulse-ansible/compose.yml` from the repository topology without `container_name:` conflicts, bound to loopback ports, and with provisional memory limits. `tests/validate_compose.py` asserts structural consistency with the root `compose.yml`.

---

## 5. Ansible Vault (Secrets Management)

Keep both the Vault password file and encrypted variables file **outside** the Git repository:

```bash
mkdir -p ~/.config/infrapulse
chmod 700 ~/.config/infrapulse

# Create a Vault password file (mode 0600)
openssl rand -base64 32 > ~/.config/infrapulse/ansible-vault.pass
chmod 600 ~/.config/infrapulse/ansible-vault.pass

# Copy the fictional example outside the repo and encrypt it
cp ansible/examples/vault.example.yml ~/.config/infrapulse/ansible-vault.yml
# Edit ~/.config/infrapulse/ansible-vault.yml with a stable staging-only password
ansible-vault encrypt ~/.config/infrapulse/ansible-vault.yml \
  --vault-password-file ~/.config/infrapulse/ansible-vault.pass
chmod 600 ~/.config/infrapulse/ansible-vault.yml
```

Never commit `vault.yml`, `.vault_pass*`, or `*.vault-pass` files.

---

## 6. Execution Procedures

### Bootstrap

```bash
ansible-playbook playbooks/bootstrap.yml
```

### Check Mode (Dry Run)

Check mode validates syntax and templates without starting containers, creating backups, or running `deploy.sh`:

```bash
ansible-playbook playbooks/configure.yml --check --diff \
  -e @~/.config/infrapulse/ansible-vault.yml \
  --vault-password-file ~/.config/infrapulse/ansible-vault.pass
```

*Note*: On a fresh host where `/opt/infrapulse-ansible` does not yet exist, `validate_compose.py` and live HTTP checks are skipped automatically in `--check` mode because target files/containers do not exist yet.

### Configure Environment

```bash
ansible-playbook playbooks/configure.yml \
  -e @~/.config/infrapulse/ansible-vault.yml \
  --vault-password-file ~/.config/infrapulse/ansible-vault.pass
```

### Deploy Verified Release

```bash
ansible-playbook playbooks/site.yml \
  -e infrapulse_deploy_enabled=true \
  -e infrapulse_release_digest=sha256:e43139aaa06323bf8427b0255b28e9720aff032fc55ebfa1f3b3c2ac361e60d3 \
  -e infrapulse_release_commit=2a19d3619741e8db7580b885556abe738a36267b \
  -e @~/.config/infrapulse/ansible-vault.yml \
  --vault-password-file ~/.config/infrapulse/ansible-vault.pass
```

### Idempotency Validation

Re-run the exact same `site.yml` command above. Expected result: `changed=0`, `failed=0`, identical container IDs, and no extra backups or migrations.

### Configuration vs. Runtime Convergence

- `configure.yml` stages rendered files, validates the effective Compose configuration, acquires `locks/deploy.lock` continuously, and restores desired files on disk.
- **File-level convergence does not reload or restart running containers.** Ansible intentionally has no handlers that implicitly restart the application.
- A same-digest `deploy.sh` no-op verifies health and exits `0` without recreating containers, so it does **not** apply changed runtime `.env` or `compose.yml` settings to already-running containers.
- When configuration changes require container recreation or service reload, run a controlled maintenance window: acquire/respect `deploy.lock`, recreate the target service with `docker compose ... up -d --no-build --force-recreate` (or deploy a new verified release via `deploy.yml`), and re-run `validate.yml`. Never bypass `deploy.lock` or migration safeguards.

---

## 7. Safe Cleanup & Troubleshooting

Stop **only** the `infrapulse-ansible` stack while preserving volumes, backups, logs, and `state/release.json`:

```bash
docker compose --project-name infrapulse-ansible \
  --env-file /opt/infrapulse-ansible/.env \
  -f /opt/infrapulse-ansible/compose.yml \
  -f /opt/infrapulse-ansible/compose.deploy.yml \
  stop
```

**Never** run `docker compose down -v` or `docker system prune` if you want to preserve database volumes or deployment evidence.

### Recovering from Interrupted Configuration Publication

If `configure.yml` is interrupted while publishing files, `state/config_publication.pending` remains on disk and both `deploy.yml` and `deploy.sh`/`rollback.sh` fail closed until resolved. Re-run `configure.yml` to re-stage, re-validate, and clear the marker safely under `deploy.lock`:

```bash
ansible-playbook playbooks/configure.yml \
  -e @~/.config/infrapulse/ansible-vault.yml \
  --vault-password-file ~/.config/infrapulse/ansible-vault.pass
```

> **Upgrading from older `lib.sh` versions**: When upgrading an existing deployment directory whose previous `scripts/deploy/lib.sh` predates `config_publication.pending` support, an interruption *before* `lib.sh` is replaced leaves the older `lib.sh` unable to block a direct manual `deploy.sh`/`rollback.sh` invocation (`deploy.yml` still blocks it). Perform that initial `configure.yml` upgrade in a maintenance window with no concurrent manual `deploy.sh`/`rollback.sh` runs, and confirm `configure.yml` finishes cleanly before any manual deployment or rollback.

### WSL2 Limitations & Future SSH-Managed Linux Servers

- **WSL2**: Docker Desktop provides the daemon; `docker` role intentionally refuses to install a second `dockerd`. `/mnt/c` permissions do not support `0600` cleanly, so Ansible runs from a Linux-native working copy and targets `/opt/infrapulse-ansible` on ext4.
- **Remote Linux servers**: Use `inventories/example/hosts.yml` as a starting point, configure SSH key authentication for a dedicated `deploy` user, install Docker Engine + `gh` CLI on the target host, and run `ansible-playbook -i inventories/example/hosts.yml ...`.
