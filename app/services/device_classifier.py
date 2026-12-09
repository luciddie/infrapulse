"""Multi-signal deterministic device classification for InfraPulse."""

from __future__ import annotations

from dataclasses import dataclass
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.services.vendor import get_vendor

VALID_CATEGORIES = (
    "Router",
    "Managed Switch",
    "Access Point",
    "IP Phone",
    "IP PBX",
    "Smart TV",
    "Server",
    "Virtual Machine",
    "IP Camera",
    "IoT Device",
    "Printer",
    "Workstation",
    "Unknown",
)


@dataclass(frozen=True)
class ClassificationResult:
    category: str
    confidence: float
    source: str
    device_model: str | None = None


def classify_signals(
    *,
    vendor: str | None = None,
    hostname: str | None = None,
    dhcp_hostname: str | None = None,
    lldp_sys_descr: str | None = None,
    snmp_sys_descr: str | None = None,
    confirmed_model: str | None = None,
    inventory_role: str | None = None,
) -> ClassificationResult:
    """Classify a device from confirmed protocol, hostname, inventory, and OUI signals.

    Never fabricates a device_model from MAC/OUI alone.
    """
    if inventory_role:
        role_map = {
            "tv": "Smart TV",
            "ip_phone": "IP Phone",
            "access_point": "Access Point",
            "iot": "IoT Device",
            "switch": "Managed Switch",
        }
        mapped = role_map.get(inventory_role.lower())
        if mapped:
            return ClassificationResult(
                category=mapped,
                confidence=0.95,
                source="inventory",
                device_model=confirmed_model,
            )

    for proto_source, descr in (("lldp", lldp_sys_descr), ("snmp", snmp_sys_descr)):
        if descr:
            low = descr.lower()
            if any(k in low for k in ("routeros", "ccr", "mikrotik", "router")):
                return ClassificationResult("Router", 0.96, proto_source, confirmed_model)
            if any(k in low for k in ("origo", "os3152", "switch", "unipoe")):
                return ClassificationResult("Managed Switch", 0.95, proto_source, confirmed_model)
            if any(k in low for k in ("ap1300", "access point", "cudy")):
                return ClassificationResult("Access Point", 0.94, proto_source, confirmed_model)
            if any(k in low for k in ("fanvil", "sip phone", "ip phone")):
                return ClassificationResult("IP Phone", 0.94, proto_source, confirmed_model)
            if any(k in low for k in ("yeastar", "pbx")):
                return ClassificationResult("IP PBX", 0.95, proto_source, confirmed_model)
            if any(k in low for k in ("proxmox", "pve", "hypervisor")):
                return ClassificationResult("Server", 0.93, proto_source, confirmed_model)

    for name_source, host in (("dhcp_hostname", dhcp_hostname), ("dns_hostname", hostname)):
        if host:
            low = host.lower()
            if any(k in low for k in ("mikrotik", "ccr", "router", "gw-")):
                return ClassificationResult("Router", 0.90, name_source, confirmed_model)
            if any(k in low for k in ("origo", "os3152", "sw-", "switch")):
                return ClassificationResult("Managed Switch", 0.89, name_source, confirmed_model)
            if any(k in low for k in ("cudy", "ap-", "ap1300", "wifi")):
                return ClassificationResult("Access Point", 0.88, name_source, confirmed_model)
            if any(k in low for k in ("fanvil", "phone", "sip-")):
                return ClassificationResult("IP Phone", 0.89, name_source, confirmed_model)
            if any(k in low for k in ("yeastar", "pbx")):
                return ClassificationResult("IP PBX", 0.90, name_source, confirmed_model)
            if any(k in low for k in ("sber", "smarttv", "tv-")):
                return ClassificationResult("Smart TV", 0.86, name_source, confirmed_model)
            if any(k in low for k in ("spruthub", "sprut", "zigbee", "iot")):
                return ClassificationResult("IoT Device", 0.86, name_source, confirmed_model)
            if any(k in low for k in ("proxmox", "pve", "srv-", "server")):
                return ClassificationResult("Server", 0.85, name_source, confirmed_model)
            if any(k in low for k in ("vm-", "qemu", "kvm")):
                return ClassificationResult("Virtual Machine", 0.82, name_source, confirmed_model)
            if any(k in low for k in ("cam", "nvr", "hikvision", "dahua")):
                return ClassificationResult("IP Camera", 0.84, name_source, confirmed_model)
            if any(k in low for k in ("printer", "hp-", "epson", "canon", "kyocera")):
                return ClassificationResult("Printer", 0.84, name_source, confirmed_model)

    if vendor:
        v = vendor.lower()
        if "fanvil" in v:
            return ClassificationResult("IP Phone", 0.88, "mac_oui", None)
        if "cudy" in v:
            return ClassificationResult("Access Point", 0.82, "mac_oui", None)
        if "unipoe" in v or "d-link" in v or "origo" in v:
            return ClassificationResult("Managed Switch", 0.85, "mac_oui", None)
        if "routerboard" in v or "mikrotik" in v:
            return ClassificationResult("Router", 0.85, "mac_oui", None)
        if "yeastar" in v:
            return ClassificationResult("IP PBX", 0.90, "mac_oui", None)
        if "proxmox" in v:
            return ClassificationResult("Server", 0.85, "mac_oui", None)
        if "shiyuan" in v or "cvte" in v or "sber" in v:
            return ClassificationResult("Smart TV", 0.70, "mac_oui", None)
        if "ip3 century" in v:
            return ClassificationResult("IoT Device", 0.65, "mac_oui", None)
        if "hikvision" in v or "dahua" in v or "axis" in v:
            return ClassificationResult("IP Camera", 0.80, "mac_oui", None)
        if "epson" in v or "kyocera" in v or "brother" in v:
            return ClassificationResult("Printer", 0.78, "mac_oui", None)

    return ClassificationResult("Unknown", 0.0, "unknown", None)


def apply_classification(
    device: Device,
    result: ClassificationResult,
    *,
    force_manual: bool = False,
) -> bool:
    """Apply classification unless the operator manually set category."""
    if device.classification_manual and not force_manual:
        return False

    changed = False
    if result.category != "Unknown" or not device.category:
        if device.category != result.category:
            device.category = result.category
            changed = True
    if device.classification_confidence != result.confidence:
        device.classification_confidence = result.confidence
        changed = True
    if device.classification_source != result.source:
        device.classification_source = result.source
        changed = True
    if result.device_model and not device.device_model:
        device.device_model = result.device_model
        changed = True
    return changed


def classify_all_devices(db: Session) -> dict:
    devices = list(db.scalars(select(Device)))
    updated = 0
    skipped_manual = 0
    for dev in devices:
        if dev.classification_manual:
            skipped_manual += 1
            continue
        res = classify_signals(
            vendor=dev.vendor,
            hostname=dev.hostname,
        )
        if apply_classification(dev, res):
            updated += 1
    db.flush()
    return {
        "total": len(devices),
        "updated": updated,
        "skipped_manual": skipped_manual,
    }


def evaluate_tv_evidence(
    device: Device,
    *,
    inventory_role: str | None = None,
    switch_ip: str | None = None,
    switch_port: str | None = None,
    room_number: str | None = None,
) -> dict:
    """Evaluate Sber TV identification state without treating MAC OUI alone as proof."""
    evidence: list[dict[str, str]] = []
    confirmed_signals = 0
    probable_signals = 0

    vendor_low = (device.vendor or "").lower()
    host_low = (device.hostname or "").lower()
    disp_low = (device.display_name or "").lower()

    if any(k in vendor_low for k in ("shiyuan", "cvte", "sber")):
        evidence.append({"signal": "mac_oui", "value": device.vendor or "", "weight": "probable"})
        probable_signals += 1

    if any(k in host_low for k in ("sber", "smarttv", "salut", "tv-")) or any(
        k in disp_low for k in ("sber", "smarttv", "tv")
    ):
        evidence.append({"signal": "hostname", "value": device.hostname or device.display_name or "", "weight": "confirmed"})
        confirmed_signals += 1

    if inventory_role == "tv" or (device.classification_manual and device.category == "Smart TV"):
        evidence.append({"signal": "inventory_or_manual", "value": "tv", "weight": "confirmed"})
        confirmed_signals += 1

    if switch_port:
        evidence.append(
            {
                "signal": "switch_port_binding",
                "value": f"{switch_ip or 'switch'}:{switch_port}",
                "weight": "corroborating",
            }
        )

    if confirmed_signals >= 1:
        tv_state = "Confirmed TV"
        confidence = 0.95
    elif probable_signals >= 1 or device.category == "Smart TV":
        tv_state = "Probable TV"
        confidence = 0.70
    else:
        tv_state = "Unidentified Device"
        confidence = 0.0

    return {
        "device_id": device.id,
        "ip_address": device.ip_address,
        "mac_address": device.mac_address,
        "vendor": device.vendor,
        "hostname": device.hostname,
        "category": device.category,
        "tv_state": tv_state,
        "confidence": confidence,
        "switch_ip": switch_ip,
        "switch_port": switch_port,
        "room_number": room_number,
        "evidence": evidence,
    }


def enrich_vendors_from_oui(db: Session, *, reclassify: bool = True) -> dict:
    """Enrich missing device vendors from the local IEEE OUI database without rescanning."""
    devices = list(db.scalars(select(Device)))
    enriched = 0
    locally_administered = 0
    missing_mac = 0
    still_unknown_oui = 0

    for dev in devices:
        if not dev.mac_address:
            missing_mac += 1
            continue
        cleaned = dev.mac_address.replace(":", "").replace("-", "").upper()
        if len(cleaned) == 12 and (int(cleaned[:2], 16) & 2):
            locally_administered += 1
            continue
        resolved = get_vendor(dev.mac_address)
        if resolved and dev.vendor != resolved:
            dev.vendor = resolved
            enriched += 1
        elif not dev.vendor:
            still_unknown_oui += 1

    db.flush()
    classify_summary = classify_all_devices(db) if reclassify else {"updated": 0, "skipped_manual": 0}
    return {
        "total_devices": len(devices),
        "vendors_enriched": enriched,
        "locally_administered_macs": locally_administered,
        "missing_mac": missing_mac,
        "still_unknown_oui": still_unknown_oui,
        "classified_updated": classify_summary["updated"],
        "skipped_manual": classify_summary["skipped_manual"],
    }
