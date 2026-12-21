"""Read-only MikroTik RouterOS v7 connector (SSH + REST API) and normalized parsers."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import re
import shlex
from typing import Any

import httpx
import paramiko

from app.integrations.sdk import (
    CollectionResult,
    IntegrationConnector,
    IntegrationError,
    NormalizedObservation,
)

# Fixed read-only RouterOS v7 command allowlist (never interpolated with user input).
ROUTEROS_READONLY_SECTIONS: dict[str, dict[str, str]] = {
    "system_identity": {"ssh": "/system/identity/print without-paging", "rest": "/rest/system/identity"},
    "system_resource": {"ssh": "/system/resource/print without-paging", "rest": "/rest/system/resource"},
    "system_routerboard": {"ssh": "/system/routerboard/print without-paging", "rest": "/rest/system/routerboard"},
    "interfaces": {"ssh": "/interface/print terse without-paging", "rest": "/rest/interface"},
    "ip_addresses": {"ssh": "/ip/address/print terse without-paging", "rest": "/rest/ip/address"},
    "arp": {"ssh": "/ip/arp/print terse without-paging", "rest": "/rest/ip/arp"},
    "dhcp_leases": {"ssh": "/ip/dhcp-server/lease/print terse without-paging", "rest": "/rest/ip/dhcp-server/lease"},
    "dhcp_servers": {"ssh": "/ip/dhcp-server/print terse without-paging", "rest": "/rest/ip/dhcp-server"},
    "ip_pools": {"ssh": "/ip/pool/print terse without-paging", "rest": "/rest/ip/pool"},
    "bridges": {"ssh": "/interface/bridge/print terse without-paging", "rest": "/rest/interface/bridge"},
    "bridge_ports": {"ssh": "/interface/bridge/port/print terse without-paging", "rest": "/rest/interface/bridge/port"},
    "bridge_hosts": {"ssh": "/interface/bridge/host/print terse without-paging", "rest": "/rest/interface/bridge/host"},
    "vlans": {"ssh": "/interface/vlan/print terse without-paging", "rest": "/rest/interface/vlan"},
    "interface_lists": {"ssh": "/interface/list/member/print terse without-paging", "rest": "/rest/interface/list/member"},
    "neighbors": {"ssh": "/ip/neighbor/print terse without-paging", "rest": "/rest/ip/neighbor"},
    "hotspot_servers": {"ssh": "/ip/hotspot/print terse without-paging", "rest": "/rest/ip/hotspot"},
    "hotspot_profiles": {"ssh": "/ip/hotspot/profile/print terse without-paging", "rest": "/rest/ip/hotspot/profile"},
    "hotspot_active": {"ssh": "/ip/hotspot/active/print terse without-paging", "rest": "/rest/ip/hotspot/active"},
    "hotspot_hosts": {"ssh": "/ip/hotspot/host/print terse without-paging", "rest": "/rest/ip/hotspot/host"},
    "routes": {"ssh": "/ip/route/print terse without-paging", "rest": "/rest/ip/route"},
    "routing_tables": {"ssh": "/routing/table/print terse without-paging", "rest": "/rest/routing/table"},
}

_SECTION_TO_KIND: dict[str, str] = {
    "system_identity": "system_identity",
    "system_resource": "system_resource",
    "system_routerboard": "system_routerboard",
    "interfaces": "interface",
    "ip_addresses": "ip_address",
    "arp": "arp_entry",
    "dhcp_leases": "dhcp_lease",
    "dhcp_servers": "dhcp_server",
    "ip_pools": "ip_pool",
    "bridges": "bridge",
    "bridge_ports": "bridge_port",
    "bridge_hosts": "bridge_host",
    "vlans": "vlan",
    "interface_lists": "interface_list_member",
    "neighbors": "neighbor",
    "hotspot_servers": "hotspot_server",
    "hotspot_profiles": "hotspot_profile",
    "hotspot_active": "hotspot_active",
    "hotspot_hosts": "hotspot_host",
    "routes": "route",
    "routing_tables": "routing_table",
}

_ALLOWED_SSH_COMMANDS = {spec["ssh"] for spec in ROUTEROS_READONLY_SECTIONS.values()}
_ALLOWED_REST_PATHS = {spec["rest"] for spec in ROUTEROS_READONLY_SECTIONS.values()}
_MAX_SECTION_BYTES = 1024 * 1024  # 1 MiB cap per section
_KEY_VAL_LINE_RE = re.compile(r"^\s*([a-zA-Z0-9_-]+):\s*(.+?)\s*$")


def is_safe_readonly_command(command: str) -> bool:
    if command not in _ALLOWED_SSH_COMMANDS:
        return False
    return not any(ch in command for ch in (";", "|", "&", "$", "`", ">", "<", "\n", "\r"))


def is_safe_rest_path(path: str) -> bool:
    return path in _ALLOWED_REST_PATHS


def redact_secrets(text: str, credentials: dict[str, Any] | None) -> str:
    if not text or not credentials:
        return text
    redacted = text
    for key in ("password", "token", "secret", "passphrase"):
        val = credentials.get(key)
        if isinstance(val, str) and len(val) >= 3:
            redacted = redacted.replace(val, "***REDACTED***")
    return redacted


def parse_routeros_output(raw: str) -> list[dict[str, Any]]:
    """Parse RouterOS v7 `print terse` or `print` key:value output into normalized dicts."""
    if not raw or not raw.strip():
        return []
    lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not lines:
        return []

    # Check if `key: value` single-item format (e.g. /system/identity/print or /system/resource/print)
    kv_items: dict[str, str] = {}
    terse_rows: list[dict[str, Any]] = []
    for line in lines:
        if "=" in line:
            row: dict[str, Any] = {}
            try:
                tokens = shlex.split(line)
            except ValueError:
                tokens = line.split()
            flags: list[str] = []
            for tok in tokens:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    row[k.strip()] = v.strip()
                elif tok.isdigit() and "index" not in row:
                    row["index"] = tok
                elif len(tok) <= 4 and tok.isalpha():
                    flags.append(tok)
            if flags:
                row["flags"] = "".join(flags)
            if row:
                terse_rows.append(row)
            continue
        m = _KEY_VAL_LINE_RE.match(line)
        if m:
            kv_items[m.group(1).strip()] = m.group(2).strip()

    if terse_rows:
        return terse_rows
    return [kv_items] if kv_items else []


def normalize_mikrotik_sections(
    sections: dict[str, Any],
    *,
    host: str,
    transport: str,
    agent_id: int | None = None,
    observed_at: str | None = None,
) -> list[NormalizedObservation]:
    ts = observed_at or datetime.now(timezone.utc).isoformat()
    provenance = (
        f"mikrotik:{transport}:agent={agent_id}" if agent_id is not None else f"mikrotik:{transport}:direct"
    )
    observations: list[NormalizedObservation] = []

    for section_name, raw_val in sections.items():
        kind = _SECTION_TO_KIND.get(section_name)
        if kind is None:
            continue
        if isinstance(raw_val, list):
            records = [r for r in raw_val if isinstance(r, dict)]
        elif isinstance(raw_val, dict):
            records = [raw_val]
        elif isinstance(raw_val, str):
            records = parse_routeros_output(raw_val)
        else:
            records = []

        for rec in records:
            observations.append(
                NormalizedObservation(
                    kind=kind,
                    source_vendor="mikrotik",
                    source_host=host,
                    observed_at=ts,
                    provenance=provenance,
                    data=rec,
                )
            )
    return observations


class _PinnedHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    def __init__(self, expected_sha256: str | None) -> None:
        self._expected = (expected_sha256 or "").strip().lower().removeprefix("sha256:")

    def missing_host_key(self, client, hostname, key) -> None:
        raw_digest = hashlib.sha256(key.asbytes()).hexdigest().lower()
        b64_digest = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode("ascii").rstrip("=")
        if not self._expected:
            raise paramiko.SSHException("SSH host key verification failed: no pinned ssh_host_key_sha256 provided")
        if not (
            hmac.compare_digest(raw_digest, self._expected)
            or hmac.compare_digest(b64_digest.lower(), self._expected)
        ):
            raise paramiko.SSHException(
                f"SSH host key mismatch for {hostname}: got sha256:{raw_digest}"
            )


class MikroTikConnector(IntegrationConnector):
    """Strict read-only MikroTik RouterOS v7 connector (SSH + REST API)."""

    vendor = "mikrotik"

    def validate_connection(
        self, config: dict[str, Any], credentials: dict[str, Any]
    ) -> tuple[bool, IntegrationError | None]:
        host = str(config.get("host") or "").strip()
        if not host:
            return False, IntegrationError(code="invalid_config", message="Host is required", retryable=False)
        transport = str(config.get("transport") or "ssh").lower()
        if transport not in {"ssh", "rest_api"}:
            return False, IntegrationError(
                code="invalid_transport",
                message="Transport must be 'ssh' or 'rest_api'",
                retryable=False,
            )
        username = str(credentials.get("username") or "").strip()
        password = str(credentials.get("password") or "")
        if not username or not password:
            return False, IntegrationError(
                code="missing_credentials",
                message="Read-only username and password are required",
                retryable=False,
            )
        if transport == "ssh" and config.get("require_host_key", True) and not config.get("ssh_host_key_sha256"):
            return False, IntegrationError(
                code="missing_host_key",
                message="Pinned ssh_host_key_sha256 is required for SSH verification",
                retryable=False,
            )
        return True, None

    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        return [
            "system_info",
            "interfaces",
            "ip_addresses",
            "arp_table",
            "dhcp_leases",
            "dhcp_servers",
            "ip_pools",
            "bridges",
            "bridge_hosts",
            "vlans",
            "neighbors",
            "hotspot",
            "routing",
        ]

    def _collect_ssh(
        self,
        *,
        host: str,
        port: int,
        config: dict[str, Any],
        credentials: dict[str, Any],
        sections_filter: list[str] | None,
    ) -> tuple[dict[str, Any], IntegrationError | None]:
        timeout = max(2, min(int(config.get("timeout_seconds") or 10), 60))
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(_PinnedHostKeyPolicy(config.get("ssh_host_key_sha256")))
        raw_sections: dict[str, Any] = {}
        try:
            client.connect(
                hostname=host,
                port=port,
                username=str(credentials["username"]),
                password=str(credentials["password"]),
                timeout=timeout,
                banner_timeout=timeout,
                auth_timeout=timeout,
                look_for_keys=False,
                allow_agent=False,
            )
            selected = sections_filter or list(ROUTEROS_READONLY_SECTIONS.keys())
            for sec in selected:
                spec = ROUTEROS_READONLY_SECTIONS.get(sec)
                if spec is None or not is_safe_readonly_command(spec["ssh"]):
                    continue
                _stdin, stdout, stderr = client.exec_command(spec["ssh"], timeout=timeout)
                out_bytes = stdout.read(_MAX_SECTION_BYTES)
                err_bytes = stderr.read(4096)
                out_text = out_bytes.decode("utf-8", errors="replace")
                if out_text.strip():
                    raw_sections[sec] = parse_routeros_output(out_text)
                elif err_bytes:
                    raw_sections[sec] = []
            return raw_sections, None
        except paramiko.AuthenticationException:
            return raw_sections, IntegrationError(
                code="auth_failed",
                message="MikroTik SSH authentication failed",
                retryable=False,
            )
        except paramiko.SSHException as exc:
            msg = redact_secrets(str(exc), credentials)
            code = "host_key_mismatch" if "mismatch" in msg.lower() or "host key" in msg.lower() else "ssh_error"
            return raw_sections, IntegrationError(code=code, message=msg, retryable=code != "host_key_mismatch")
        except TimeoutError:
            return raw_sections, IntegrationError(
                code="connection_timeout",
                message=f"SSH connection to {host}:{port} timed out",
                retryable=True,
            )
        except OSError as exc:
            return raw_sections, IntegrationError(
                code="connection_error",
                message=redact_secrets(str(exc), credentials),
                retryable=True,
            )
        finally:
            client.close()

    def _collect_rest(
        self,
        *,
        host: str,
        port: int,
        config: dict[str, Any],
        credentials: dict[str, Any],
        sections_filter: list[str] | None,
    ) -> tuple[dict[str, Any], IntegrationError | None]:
        timeout = max(2, min(int(config.get("timeout_seconds") or 10), 60))
        scheme = "http" if config.get("allow_insecure_http") else "https"
        verify: bool | str = config.get("tls_ca_file") or bool(config.get("tls_verify", True))
        base_url = f"{scheme}://{host}:{port}"
        raw_sections: dict[str, Any] = {}
        try:
            with httpx.Client(
                base_url=base_url,
                auth=(str(credentials["username"]), str(credentials["password"])),
                verify=verify,
                timeout=timeout,
            ) as http_client:
                selected = sections_filter or list(ROUTEROS_READONLY_SECTIONS.keys())
                for sec in selected:
                    spec = ROUTEROS_READONLY_SECTIONS.get(sec)
                    if spec is None or not is_safe_rest_path(spec["rest"]):
                        continue
                    resp = http_client.get(spec["rest"])
                    if resp.status_code == 401:
                        return raw_sections, IntegrationError(
                            code="auth_failed",
                            message="MikroTik REST API authentication failed",
                            retryable=False,
                        )
                    if resp.status_code == 404:
                        raw_sections[sec] = []
                        continue
                    resp.raise_for_status()
                    if len(resp.content) > _MAX_SECTION_BYTES:
                        return raw_sections, IntegrationError(
                            code="response_too_large",
                            message=f"Section {sec} exceeded size limit",
                            retryable=False,
                        )
                    raw_sections[sec] = resp.json()
            return raw_sections, None
        except httpx.TimeoutException:
            return raw_sections, IntegrationError(
                code="connection_timeout",
                message=f"REST API connection to {base_url} timed out",
                retryable=True,
            )
        except httpx.HTTPError as exc:
            return raw_sections, IntegrationError(
                code="rest_error",
                message=redact_secrets(str(exc), credentials),
                retryable=True,
            )

    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        merged_cfg = {"host": host, **config}
        ok, err = self.validate_connection(merged_cfg, credentials)
        if not ok:
            return CollectionResult(ok=False, error=err)

        transport = str(merged_cfg.get("transport") or "ssh").lower()
        port = int(merged_cfg.get("port") or (22 if transport == "ssh" else 443))
        sections_filter = merged_cfg.get("sections") if isinstance(merged_cfg.get("sections"), list) else None

        if transport == "ssh":
            raw_sections, collect_err = self._collect_ssh(
                host=host,
                port=port,
                config=merged_cfg,
                credentials=credentials,
                sections_filter=sections_filter,
            )
        else:
            raw_sections, collect_err = self._collect_rest(
                host=host,
                port=port,
                config=merged_cfg,
                credentials=credentials,
                sections_filter=sections_filter,
            )

        now = datetime.now(timezone.utc).isoformat()
        observations = normalize_mikrotik_sections(
            raw_sections,
            host=host,
            transport=transport,
            agent_id=agent_id,
            observed_at=now,
        )
        if collect_err is not None:
            return CollectionResult(ok=False, observations=observations, error=collect_err, collected_at=now)
        return CollectionResult(ok=True, observations=observations, collected_at=now)
