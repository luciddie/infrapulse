# Upgrade & Rollback Guide

## v2.1.0 -> v2.2.0

### Upgrade

1. Back up the PostgreSQL database before upgrading and verify the backup checksum/restore on an isolated database:
   ```powershell
   docker compose exec -T postgres pg_dump -U infrapulse -d <db_name> -Fc -f /tmp/pre_v220.dump
   ```
2. Pin the verified `v2.2.0` immutable GHCR digests (`infrapulse` and `infrapulse-frontend`) in `compose.yml`.
3. Deploy the updated stack:
   ```powershell
   docker compose up -d --wait
   ```
   The `migrate` service runs `alembic upgrade head` (`g4b5c6d7e8f9` -> `h5c6d7e8f9a0` -> `i6d7e8f9a0b1` -> `j7e8f9a0b1c2` -> `k8f9a0b1c2d3` -> `l9a0b1c2d3e4` -> `m0b1c2d3e4f5`).
4. Verify `/ready` returns `connected` and `alembic current` reports `m0b1c2d3e4f5 (head)`.

### Rollback

1. Stop `app` and `frontend` (`docker compose stop app frontend`).
2. Either restore the pre-upgrade dump into a clean database, or downgrade the schema if preserving pre-existing `v2.1.0` tables:
   ```powershell
   docker compose exec -T app alembic downgrade g4b5c6d7e8f9
   ```
3. Revert `compose.yml` to the pinned `v2.1.0` image digests and run `docker compose up -d --wait`.

---

## v1.8.0 -> v1.9.0

## Upgrade

1. Back up the live database before upgrading:
   ```powershell
   .\scripts\hotel\infrapulse-ctl.ps1 Backup
   ```
2. Verify the dump SHA-256 and test restore on an isolated database if needed.
3. Build or pull `v1.9.0` images and start the stack:
   ```powershell
   docker compose up -d
   ```
   The `migrate` service automatically runs `alembic upgrade head` (`f8a9b0c1d2e3` -> `a1b2c3d4e5f6` -> `b2c3d4e5f6a7`).

## Rollback

1. Stop the `app` and `frontend` containers (`docker compose stop app frontend`).
2. Restore the pre-upgrade dump using `.\scripts\hotel\infrapulse-ctl.ps1 Restore -BackupFile <dump>`.
3. Revert `compose.yml` to the `v1.8.0` image digests and run `docker compose up -d`.
