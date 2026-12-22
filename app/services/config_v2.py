"""Phase 4A Configuration Management v2: adapters, secret redaction, SHA-256 deduplication, diffing, and retention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import hashlib
import re
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.config_v2 import ConfigSnapshotV2
from app.models.device import Device
from app.services.change_stream import record_infrastructure_change

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(\b(?:password|secret|passphrase|pre-shared-key|psk|api[-_]?key|token|private[-_]?key|community|auth[-_]?pass|priv[-_]?pass)\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(\bsnmp-server\s+community\s+)(\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(\b(?:username|user)\s+\S+\s+(?:password|secret)\s+(?:\d+\s+)?)(\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(-----BEGIN [A-Z ]+PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+PRIVATE KEY-----)"), "[REDACTED PRIVATE KEY]"),
)


def redact_config_secrets(raw_text: str) -> str:
    """Strip credentials, PSKs, SNMP communities, and private keys before persistence or export."""
    cleaned = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


class BaseConfigAdapter:
    name: str = "generic"
    display_name: str = "Generic Text Configuration"

    def parse_sections(self, text: str) -> dict[str, list[str]]:
        sections: dict[str, list[str]] = {"global": []}
        current = "global"
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                current = stripped.strip("[]")
                sections.setdefault(current, [])
                continue
            sections.setdefault(current, []).append(line)
        return {k: v for k, v in sections.items() if v or k != "global"}

    def mock_snapshot(self, device: Device) -> str:
        return (
            f"# Generic configuration for {device.hostname or device.ip_address}\n"
            f"hostname {device.hostname or device.ip_address}\n"
            f"management-ip {device.ip_address}\n"
            f"snmp community=[REDACTED]\n"
        )


class MikroTikConfigAdapter(BaseConfigAdapter):
    name = "mikrotik"
    display_name = "MikroTik RouterOS"

    def parse_sections(self, text: str) -> dict[str, list[str]]:
        sections: dict[str, list[str]] = {}
        current = "/system"
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("/") and not stripped.startswith("//"):
                current = stripped
                sections.setdefault(current, [])
                continue
            sections.setdefault(current, []).append(line)
        return sections

    def mock_snapshot(self, device: Device) -> str:
        return (
            f"/system identity\nset name={device.hostname or device.ip_address}\n"
            f"/interface bridge\nadd name=bridge-lan vlan-filtering=yes\n"
            f"/ip address\nadd address={device.ip_address}/24 interface=bridge-lan\n"
            f"/ip service\nset telnet disabled=yes\nset api-ssl disabled=no\n"
        )


class OrigoConfigAdapter(BaseConfigAdapter):
    name = "origo"
    display_name = "ORIGO Managed Switch"

    def parse_sections(self, text: str) -> dict[str, list[str]]:
        sections: dict[str, list[str]] = {}
        current = "system"
        for line in text.splitlines():
            stripped = line.strip()
            if stripped in {"!", "#"}:
                continue
            if stripped.startswith(("interface ", "vlan ", "spanning-tree", "ip ")):
                current = stripped.split()[0]
                sections.setdefault(current, [])
            sections.setdefault(current, []).append(line)
        return sections

    def mock_snapshot(self, device: Device) -> str:
        return (
            f"hostname {device.hostname or device.ip_address}\n"
            f"vlan 10,20,100\n!\n"
            f"interface GigabitEthernet1/0/1\n switchport mode trunk\n!\n"
            f"ip address {device.ip_address} 255.255.255.0\n"
        )


CONFIG_ADAPTERS: dict[str, BaseConfigAdapter] = {
    "mikrotik": MikroTikConfigAdapter(),
    "origo": OrigoConfigAdapter(),
    "generic": BaseConfigAdapter(),
}


def capture_config_snapshot(
    db: Session,
    *,
    device: Device,
    adapter_name: str = "generic",
    source: str = "mock",
    raw_text: str | None = None,
    captured_at: datetime | None = None,
) -> dict[str, Any]:
    """Redact secrets, SHA-256 deduplicate, persist snapshot, and emit Change Stream events on diff."""
    adapter = CONFIG_ADAPTERS.get(adapter_name)
    if adapter is None:
        raise ValueError(f"Unsupported config adapter: {adapter_name}")

    now = captured_at or datetime.now(timezone.utc)
    candidate = raw_text if raw_text is not None else adapter.mock_snapshot(device)
    sanitized = redact_config_secrets(candidate)
    sha = hashlib.sha256(sanitized.encode("utf-8")).hexdigest()
    sections = list(adapter.parse_sections(sanitized).keys())

    latest = db.scalar(
        select(ConfigSnapshotV2)
        .where(ConfigSnapshotV2.device_id == device.id)
        .order_by(ConfigSnapshotV2.version_number.desc(), ConfigSnapshotV2.id.desc())
        .limit(1)
    )

    if latest is not None and latest.sha256 == sha:
        return {
            "deduplicated": True,
            "changed": False,
            "snapshot": serialize_snapshot(latest, include_content=False),
        }

    next_ver = (latest.version_number + 1) if latest is not None else 1
    snap = ConfigSnapshotV2(
        site_id=device.site_id,
        device_id=device.id,
        adapter=adapter.name,
        source=source,
        sha256=sha,
        version_number=next_ver,
        content_redacted=sanitized,
        sections_json=sections,
        line_count=len(sanitized.splitlines()),
        captured_at=now,
    )
    db.add(snap)
    db.flush()

    changed = latest is not None
    if changed:
        record_infrastructure_change(
            db,
            device_id=device.id,
            site_id=device.site_id,
            category="config_change",
            event_type="CONFIG_DRIFT",
            severity="warning",
            source=f"config_v2:{adapter.name}",
            summary=f"Config v{next_ver} changed on {device.hostname or device.ip_address} (sha256:{sha[:10]})",
            details={
                "snapshot_id": snap.id,
                "previous_snapshot_id": latest.id,
                "adapter": adapter.name,
                "sha256": sha,
            },
        )
    db.commit()
    db.refresh(snap)
    return {
        "deduplicated": False,
        "changed": changed,
        "snapshot": serialize_snapshot(snap, include_content=False),
    }


def serialize_snapshot(snap: ConfigSnapshotV2, *, include_content: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": snap.id,
        "site_id": snap.site_id,
        "device_id": snap.device_id,
        "adapter": snap.adapter,
        "source": snap.source,
        "sha256": snap.sha256,
        "version_number": snap.version_number,
        "sections": snap.sections_json or [],
        "line_count": snap.line_count,
        "captured_at": snap.captured_at.isoformat() if snap.captured_at else None,
    }
    if include_content:
        data["content"] = snap.content_redacted
    return data


def _filter_section(adapter_name: str, text: str, section: str | None) -> list[str]:
    if not section or section == "all":
        return text.splitlines()
    adapter = CONFIG_ADAPTERS.get(adapter_name, CONFIG_ADAPTERS["generic"])
    sec_map = adapter.parse_sections(text)
    return sec_map.get(section, [])


def compare_config_snapshots(
    left: ConfigSnapshotV2,
    right: ConfigSnapshotV2,
    *,
    section: str | None = None,
) -> dict[str, Any]:
    """Produce unified diff, parallel (side-by-side) rows, and summary counts."""
    left_lines = _filter_section(left.adapter, left.content_redacted, section)
    right_lines = _filter_section(right.adapter, right.content_redacted, section)

    unified = list(
        difflib.unified_diff(
            left_lines,
            right_lines,
            fromfile=f"v{left.version_number} ({left.sha256[:8]})",
            tofile=f"v{right.version_number} ({right.sha256[:8]})",
            lineterm="",
        )
    )

    sm = difflib.SequenceMatcher(None, left_lines, right_lines)
    parallel: list[dict[str, Any]] = []
    added = 0
    removed = 0
    modified = 0
    unchanged = 0

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                unchanged += 1
                parallel.append(
                    {
                        "type": "unchanged",
                        "left_line": i1 + k + 1,
                        "right_line": j1 + k + 1,
                        "left": left_lines[i1 + k],
                        "right": right_lines[j1 + k],
                    }
                )
        elif tag == "replace":
            span = max(i2 - i1, j2 - j1)
            for k in range(span):
                l_txt = left_lines[i1 + k] if i1 + k < i2 else None
                r_txt = right_lines[j1 + k] if j1 + k < j2 else None
                modified += 1
                parallel.append(
                    {
                        "type": "modified",
                        "left_line": (i1 + k + 1) if l_txt is not None else None,
                        "right_line": (j1 + k + 1) if r_txt is not None else None,
                        "left": l_txt,
                        "right": r_txt,
                    }
                )
        elif tag == "delete":
            for k in range(i2 - i1):
                removed += 1
                parallel.append(
                    {
                        "type": "removed",
                        "left_line": i1 + k + 1,
                        "right_line": None,
                        "left": left_lines[i1 + k],
                        "right": None,
                    }
                )
        elif tag == "insert":
            for k in range(j2 - j1):
                added += 1
                parallel.append(
                    {
                        "type": "added",
                        "left_line": None,
                        "right_line": j1 + k + 1,
                        "left": None,
                        "right": right_lines[j1 + k],
                    }
                )

    all_sections = sorted(set(left.sections_json or []) | set(right.sections_json or []))
    return {
        "left": serialize_snapshot(left, include_content=False),
        "right": serialize_snapshot(right, include_content=False),
        "section": section or "all",
        "available_sections": all_sections,
        "summary": {
            "added": added,
            "removed": removed,
            "modified": modified,
            "unchanged": unchanged,
        },
        "unified": unified,
        "parallel": parallel[:2000],
    }


def apply_config_v2_retention(
    db: Session,
    *,
    keep_last: int = 5,
    max_age_days: int = 90,
    site_id: int | None = None,
) -> int:
    """Delete expired snapshots while preserving at least `keep_last` snapshots per device."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, max_age_days))
    stmt = select(ConfigSnapshotV2.device_id).distinct()
    if site_id is not None:
        stmt = stmt.where(ConfigSnapshotV2.site_id == site_id)
    device_ids = list(db.scalars(stmt))

    deleted_total = 0
    for did in device_ids:
        rows = list(
            db.scalars(
                select(ConfigSnapshotV2)
                .where(ConfigSnapshotV2.device_id == did)
                .order_by(ConfigSnapshotV2.version_number.desc(), ConfigSnapshotV2.id.desc())
            )
        )
        for idx, snap in enumerate(rows):
            if idx >= keep_last and snap.captured_at < cutoff:
                db.delete(snap)
                deleted_total += 1
    if deleted_total:
        db.commit()
    return deleted_total
