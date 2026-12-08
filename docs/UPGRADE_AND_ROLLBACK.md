# Upgrade & Rollback Guide (v1.8.0 -> v1.9.0)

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
