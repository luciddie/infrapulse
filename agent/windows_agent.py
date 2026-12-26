"""Native Windows Network Agent for InfraPulse.

Runs on the Windows workstation with physical LAN access, automatically
excludes VPN/WSL/Docker adapters, verifies OS routing before scanning,
reuses InfraPulse's ICMP/ARP/DNS/OUI modules, and communicates with the
Backend via X-Agent-Token over HTTP(S).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timezone
import ipaddress
import json
import logging
import os
import platform
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.services.arp import get_arp_table
from app.services.dns import get_hostname
from app.services.icmp import ping_host
from app.services.interfaces import get_interfaces, verify_route_for_cidr
from app.services.vendor import get_vendor

def _resolve_hostname_bounded(ip: str, timeout: float = 2.0) -> str | None:
    """Enforce a hard wall-clock bound on reverse DNS (OS gethostbyaddr ignores socket timeout)."""
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(get_hostname, ip)
    try:
        return future.result(timeout=timeout)
    except (FutureTimeoutError, Exception):
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def acquire_single_instance_lock(lock_path: Path | None = None):
    """Ensure only one Windows Agent process runs per host."""
    target = lock_path or (Path(tempfile.gettempdir()) / "infrapulse-windows-agent.lock")
    fh = open(target, "a+")
    if platform.system() == "Windows":
        import msvcrt

        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            fh.close()
            raise RuntimeError(f"Another InfraPulse Windows Agent instance is already running ({target})") from exc
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    return fh
AGENT_VERSION = "2.3.0-rc.10"
logger = logging.getLogger("infrapulse.windows_agent")


def select_physical_interface(
    interfaces: list[dict],
    target_cidr: str | None = None,
    preferred_ip: str | None = None,
) -> dict | None:
    """Select an Up physical non-VPN/non-virtual interface."""
    if preferred_ip:
        for iface in interfaces:
            if iface.get("ip") == preferred_ip and iface.get("status") == "Up" and not iface.get("virtual"):
                return iface
        return None

    candidates = [
        iface
        for iface in interfaces
        if iface.get("status") == "Up"
        and iface.get("physical")
        and not iface.get("virtual")
        and iface.get("recommended")
    ]
    if target_cidr:
        target_net = ipaddress.IPv4Network(target_cidr, strict=False)
        matching = []
        for iface in candidates:
            try:
                iface_net = ipaddress.IPv4Network(iface["network"], strict=False)
                if target_net.subnet_of(iface_net):
                    matching.append(iface)
            except (KeyError, ValueError):
                continue
        if matching:
            return matching[0]
    return candidates[0] if candidates else None


def build_scan_segments(
    target_cidr: str,
    segment_prefix: int | None,
    completed_segments: list[str] | None = None,
) -> list[tuple[str, list[str]]]:
    """Split target_cidr into segments while preserving /24 boundary hosts valid in parent CIDR."""
    parent_net = ipaddress.IPv4Network(target_cidr, strict=False)
    done_set = set(completed_segments or [])

    if parent_net.prefixlen >= 31:
        seg_str = str(parent_net)
        if seg_str in done_set:
            return []
        return [(seg_str, [str(ip) for ip in parent_net])]

    if segment_prefix is None or segment_prefix <= parent_net.prefixlen:
        seg_str = str(parent_net)
        if seg_str in done_set:
            return []
        return [(seg_str, [str(ip) for ip in parent_net.hosts()])]

    segments: list[tuple[str, list[str]]] = []
    for sub in parent_net.subnets(new_prefix=segment_prefix):
        seg_str = str(sub)
        if seg_str in done_set:
            continue
        hosts = [
            str(ip)
            for ip in sub
            if parent_net.network_address < ip < parent_net.broadcast_address
        ]
        if hosts:
            segments.append((seg_str, hosts))
    return segments


class AgentClient:
    """Minimal stdlib HTTP client for InfraPulse Agent Runtime API."""

    def __init__(self, server_url: str, token: str, timeout: float = 20.0) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def post_json(self, path: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            url=f"{self.server_url}{path}",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Agent-Token": self.token,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} on {path}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Connection error on {path}: {exc.reason}") from exc


def send_lease_heartbeat(client: AgentClient, job_uid: str, lease_token: str | None) -> bool:
    if not lease_token:
        return False
    try:
        resp = client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/lease-heartbeat",
            {"lease_token": lease_token},
        )
        return bool(resp.get("cancel_requested", False))
    except Exception as exc:
        logger.debug("Lease heartbeat skipped/failed for %s: %s", job_uid, exc)
        return False


def load_local_credentials(credential_ref: str | None) -> dict:
    """Resolve credentials locally on the agent by reference (never transmitted in job payloads)."""
    if not credential_ref:
        return {}
    ref = str(credential_ref).strip()
    env_key = f"INFRAPULSE_CRED_{ref.upper().replace('-', '_')}"
    raw_env = os.environ.get(env_key)
    if raw_env:
        try:
            parsed = json.loads(raw_env)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    cred_file = os.environ.get(
        "INFRAPULSE_AGENT_CREDENTIALS_FILE",
        os.path.join(os.environ.get("LOCALAPPDATA", "."), "InfraPulse", "agent_credentials.json"),
    )
    if os.path.exists(cred_file):
        try:
            with open(cred_file, "r", encoding="utf-8") as fh:
                all_creds = json.load(fh)
            entry = all_creds.get(ref) if isinstance(all_creds, dict) else None
            if isinstance(entry, dict):
                return entry
        except (OSError, ValueError):
            pass
    return {}


def execute_collector_job(client: AgentClient, job: dict) -> None:
    job_uid = job["job_uid"]
    lease_token = job.get("lease_token")
    spec = job.get("collector_spec") or {}
    vendor = str(spec.get("vendor") or "generic")
    host = str(spec.get("host") or job.get("target_cidr", "").split("/")[0])
    if not host or vendor not in {"mikrotik", "origo", "snmp", "lldp", "fdb", "generic"}:
        client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/collector-results",
            {
                "lease_token": lease_token,
                "status": "failed",
                "observations": [],
                "error_message": f"Unsupported collector vendor '{vendor}'",
            },
        )
        return

    from app.integrations.sdk import get_connector

    creds = load_local_credentials(spec.get("credential_ref"))
    send_lease_heartbeat(client, job_uid, lease_token)
    connector = get_connector(vendor)
    result = connector.collect_readonly(
        host=host,
        config=spec,
        credentials=creds,
        agent_id=job.get("agent_id"),
    )
    obs_list = [o.to_dict() for o in result.observations][:5000]
    client.post_json(
        f"/api/agent-runtime/jobs/{job_uid}/collector-results",
        {
            "lease_token": lease_token,
            "status": "completed" if result.ok else "failed",
            "observations": obs_list,
            "structured_error": result.error.to_dict() if result.error else None,
            "error_message": result.error.message if result.error else None,
        },
    )


def parse_allowed_vpn_interfaces(raw_values: list[str] | None = None, env_value: str | None = None) -> list[str]:
    """Parse explicit admin VPN interface allowlist from CLI flags and/or env var."""
    items: list[str] = []
    for raw in raw_values or []:
        for part in str(raw).split(","):
            name = part.strip()
            if name and name not in items:
                items.append(name)
    if env_value:
        for part in str(env_value).split(","):
            name = part.strip()
            if name and name not in items:
                items.append(name)
    return items


def execute_scan_job(
    client: AgentClient,
    job: dict,
    interfaces: list[dict],
    *,
    allowed_vpn_interfaces: list[str] | None = None,
) -> None:
    job_uid = job["job_uid"]
    lease_token = job.get("lease_token")
    target_cidr = job["target_cidr"]
    workers = max(1, min(int(job.get("workers") or 4), 16))
    resolve_dns = bool(job.get("resolve_dns", True))
    segment_prefix = job.get("segment_prefix")
    completed_segments = list(job.get("completed_segments") or [])

    selected = select_physical_interface(
        interfaces,
        target_cidr=target_cidr,
        preferred_ip=job.get("interface_ip"),
    )
    if selected is None and not allowed_vpn_interfaces:
        client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/results",
            {
                "lease_token": lease_token,
                "status": "failed",
                "hosts": [],
                "completed_segments": completed_segments,
                "error_message": "No active physical non-VPN interface matches target network",
            },
        )
        return

    route_check = verify_route_for_cidr(
        target_cidr,
        interface_ip=selected["ip"] if selected is not None else None,
        allowed_vpn_interfaces=allowed_vpn_interfaces,
    )
    if not route_check.get("ok"):
        client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/results",
            {
                "lease_token": lease_token,
                "status": "failed",
                "hosts": [],
                "completed_segments": completed_segments,
                "error_message": route_check.get("reason") or "Route verification failed",
            },
        )
        return

    exec_timeout = int(job.get("execution_timeout") or (45 if job.get("job_type") == "ping_batch" else 300))
    deadline = time.monotonic() + exec_timeout
    last_lease_hb = time.monotonic()

    segments = build_scan_segments(target_cidr, segment_prefix, completed_segments)
    total_hosts = max(1, int(job.get("progress_total") or sum(len(h) for _, h in segments)))
    done_count = int(job.get("progress_done") or 0)
    discovered_hosts: list[dict] = []
    cancelled = False

    if job.get("job_type") == "ping_batch":
        all_hosts = [ip for _, h_list in segments for ip in h_list]
        ping_results: list[dict] = []
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(ping_host, ip, source_ip=selected["ip"]) for ip in all_hosts]
            for fut in futures:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    for pending in futures:
                        pending.cancel()
                    client.post_json(
                        f"/api/agent-runtime/jobs/{job_uid}/results",
                        {
                            "lease_token": lease_token,
                            "status": "failed",
                            "hosts": [],
                            "completed_segments": completed_segments,
                            "error_message": f"Execution timeout ({exec_timeout}s) exceeded",
                        },
                    )
                    return
                ping_results.append(fut.result(timeout=remaining))
        batch_hosts = [
            {
                "ip": item["ip"],
                "status": "online" if item["status"] == "online" else "offline",
                "latency_ms": item.get("latency_ms"),
            }
            for item in ping_results
        ]
        client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/results",
            {
                "lease_token": lease_token,
                "status": "completed",
                "hosts": batch_hosts,
                "completed_segments": [target_cidr],
            },
        )
        return

    for seg_cidr, hosts in segments:
        batch_size = 32
        ping_results: list[dict] = []
        for idx in range(0, len(hosts), batch_size):
            batch = hosts[idx : idx + batch_size]
            with ThreadPoolExecutor(max_workers=workers) as executor:
                batch_res = list(
                    executor.map(
                        lambda ip: ping_host(ip, source_ip=selected["ip"]),
                        batch,
                    )
                )
            ping_results.extend(batch_res)
            done_count = min(total_hosts, done_count + len(batch))

            if time.monotonic() > deadline:
                client.post_json(
                    f"/api/agent-runtime/jobs/{job_uid}/results",
                    {
                        "lease_token": lease_token,
                        "status": "failed",
                        "hosts": discovered_hosts,
                        "completed_segments": completed_segments,
                        "error_message": f"Execution timeout ({exec_timeout}s) exceeded",
                    },
                )
                return

            if (time.monotonic() - last_lease_hb) >= 20.0:
                if send_lease_heartbeat(client, job_uid, lease_token):
                    cancelled = True
                    break
                last_lease_hb = time.monotonic()

            progress_resp = client.post_json(
                f"/api/agent-runtime/jobs/{job_uid}/progress",
                {
                    "lease_token": lease_token,
                    "progress_done": done_count,
                    "progress_total": total_hosts,
                    "current_segment": seg_cidr,
                    "completed_segments": completed_segments,
                },
            )
            if progress_resp.get("cancel_requested"):
                cancelled = True
                break

        arp_table = get_arp_table(selected["ip"], interface_name=selected.get("name"))
        online_items = [
            item for item in ping_results
            if item["status"] == "online" or arp_table.get(item["ip"]) is not None
        ]
        hostnames: dict[str, str | None] = {}
        if resolve_dns and online_items:
            online_ips = [item["ip"] for item in online_items if item["status"] == "online"]
            if online_ips:
                with ThreadPoolExecutor(max_workers=workers) as dns_exec:
                    resolved = list(dns_exec.map(_resolve_hostname_bounded, online_ips))
                hostnames = dict(zip(online_ips, resolved))

        for item in online_items:
            ip = item["ip"]
            mac = arp_table.get(ip)
            if ip == selected.get("ip"):
                mac = selected.get("mac")
            discovered_hosts.append(
                {
                    "ip": ip,
                    "status": "online",
                    "mac": mac,
                    "hostname": hostnames.get(ip),
                    "vendor": get_vendor(mac),
                    "latency_ms": item.get("latency_ms"),
                }
            )

        if cancelled:
            break
        completed_segments.append(seg_cidr)
        progress_resp = client.post_json(
            f"/api/agent-runtime/jobs/{job_uid}/progress",
            {
                "lease_token": lease_token,
                "progress_done": done_count,
                "progress_total": total_hosts,
                "current_segment": seg_cidr,
                "completed_segments": completed_segments,
            },
        )
        if progress_resp.get("cancel_requested"):
            cancelled = True
            break

    client.post_json(
        f"/api/agent-runtime/jobs/{job_uid}/results",
        {
            "lease_token": lease_token,
            "status": "cancelled" if cancelled else "completed",
            "hosts": discovered_hosts,
            "completed_segments": completed_segments,
            "error_message": "Cancelled by operator" if cancelled else None,
        },
    )


def send_heartbeat(client: AgentClient) -> list[dict]:
    interfaces = get_interfaces()
    active = select_physical_interface(interfaces)
    client.post_json(
        "/api/agent-runtime/heartbeat",
        {
            "hostname": socket.gethostname(),
            "platform": "windows" if platform.system() == "Windows" else "linux",
            "agent_version": AGENT_VERSION,
            "interfaces": interfaces,
            "active_interface": active,
            "capabilities": {
                "icmp": True,
                "arp": True,
                "dns": True,
                "oui": True,
                "segmented_scan": True,
                "route_check": True,
                "vpn_exclusion": True,
                "collector_collect": True,
                "mikrotik_readonly": True,
                "reported_at": datetime.now(timezone.utc).isoformat(),
            },
        },
    )
    return interfaces


def run_agent_loop(
    server_url: str,
    token: str,
    *,
    poll_interval: float = 5.0,
    heartbeat_interval: float = 20.0,
    once: bool = False,
    allowed_vpn_interfaces: list[str] | None = None,
) -> None:
    client = AgentClient(server_url=server_url, token=token)
    last_hb = 0.0
    interfaces: list[dict] = []

    while True:
        now = time.monotonic()
        try:
            if not interfaces or (now - last_hb) >= heartbeat_interval:
                interfaces = send_heartbeat(client)
                last_hb = now

            claim = client.post_json("/api/agent-runtime/jobs/claim", {})
            job = claim.get("job")
            if job:
                logger.info("Claimed job %s (%s)", job["job_uid"], job["target_cidr"])
                if job.get("job_type") == "collector_collect":
                    execute_collector_job(client, job)
                else:
                    interfaces = get_interfaces()
                    execute_scan_job(
                        client,
                        job,
                        interfaces,
                        allowed_vpn_interfaces=allowed_vpn_interfaces,
                    )
                last_hb = 0.0
        except Exception as exc:
            logger.warning("Agent cycle error: %s", exc)

        if once:
            break
        time.sleep(poll_interval)


def main() -> None:
    socket.setdefaulttimeout(2.0)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="InfraPulse Windows Network Agent")
    parser.add_argument(
        "--server",
        default=os.environ.get("INFRAPULSE_SERVER_URL", "http://127.0.0.1:8088"),
        help="InfraPulse server URL",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("INFRAPULSE_AGENT_TOKEN", ""),
        help="Agent authentication token",
    )
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--heartbeat-interval", type=float, default=20.0)
    parser.add_argument("--once", action="store_true", help="Run a single heartbeat+claim cycle")
    parser.add_argument(
        "--allow-vpn-interface",
        action="append",
        default=[],
        help="Explicitly allow OS route through a named admin VPN adapter (repeatable or comma-separated)",
    )
    args = parser.parse_args()

    allowed_vpn_interfaces = parse_allowed_vpn_interfaces(
        args.allow_vpn_interface,
        os.environ.get("INFRAPULSE_ALLOWED_VPN_INTERFACES", ""),
    )

    if not args.token:
        parser.error("Provide --token or set INFRAPULSE_AGENT_TOKEN")

    lock_handle = None
    if not args.once:
        lock_handle = acquire_single_instance_lock()

    try:
        run_agent_loop(
            server_url=args.server,
            token=args.token,
            poll_interval=args.poll_interval,
            heartbeat_interval=args.heartbeat_interval,
            once=args.once,
            allowed_vpn_interfaces=allowed_vpn_interfaces,
        )
    finally:
        if lock_handle is not None:
            lock_handle.close()


if __name__ == "__main__":
    main()
