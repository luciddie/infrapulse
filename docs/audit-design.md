# Operator Identity & Audit Integrity Design (v1.4.0)

## 1. Current State & Constraint

In `v1.3.x`, `device_audit` records metadata diffs (`device_id`, `action`, `changes`, `created_at`) without attributing a specific human operator. When `API_AUTH_ENABLED=false` (local lab) or when using a single shared static `X-API-Key`, the server has **no cryptographically verified per-user identity** — therefore InfraPulse deliberately refuses to fabricate a placeholder `actor` string.

## 2. Target Operator Identification Architecture

1. **Verified Identity Sources Only:**
   - **OIDC / JWT Bearer (`Authorization: Bearer <token>`):** Verify signature against configured JWKS, validate `iss`/`aud`/`exp`, and extract immutable `sub` (plus display `preferred_username`/`email` as non-authoritative metadata).
   - **Per-Operator API Keys (hashed at rest):** Store SHA-256/Argon2id key hashes mapped to `(operator_id, role, status)` in an `operators` table instead of a single shared key.
   - **Unauthenticated Local Lab (`ENVIRONMENT=development`, `API_AUTH_ENABLED=false`):** Must record `auth_context="unauthenticated_local"` and `actor_id=NULL` rather than spoofing an operator name.
2. **Audit Schema Evolution (Next Minor Migration):**
   - Add nullable `actor_id`, `actor_type` (`oidc_subject | api_key | unauthenticated_local`), and `request_id` columns to `device_audit`.
   - Never trust client-supplied headers like `X-Operator-Name` without cryptographic verification.

## 3. Tamper-Evident Audit Log Model

To move beyond a standard mutable table:
1. **Append-Only Database Controls:** Add a PostgreSQL `BEFORE UPDATE OR DELETE` trigger raising an exception on `device_audit`, and separate application DB role privileges (`INSERT, SELECT` only on `device_audit`, no `UPDATE`/`DELETE`/`TRUNCATE`).
2. **Retention across Device Deletion:** Replace `ON DELETE CASCADE` on `device_audit.device_id` with `ON DELETE SET NULL` (preserving `device_ip_snapshot` / `device_hostname_snapshot`) so deleting a device does not erase its historical audit trail.
3. **Optional Hash Chaining:** Compute `entry_hash = SHA-256(prev_hash || id || created_at || actor_id || changes)` for verifiable sequential integrity.
