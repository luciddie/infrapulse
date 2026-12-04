"""Conservative LLDP resolution against existing inventory only."""
from datetime import datetime
import re

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.ip_conflict import IpConflict
from app.models.topology import NetworkInterface
from app.services.lldp.normalizer import LocalPort, Neighbor

_MAC = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


def resolve_local_interface(
    db: Session, device_id: int, port: LocalPort, *, fresh_after: datetime,
) -> NetworkInterface | None:
    """Match explicit interface name or MAC; never assume port number == ifIndex."""
    if fresh_after.tzinfo is None or fresh_after.utcoffset() is None:
        raise ValueError("Freshness cutoff must be timezone-aware")
    if port.subtype == 5:
        try:
            name = port.identifier.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return None
        if not name or len(name) > 255 or not name.isprintable():
            return None
        condition = NetworkInterface.name == name
    elif port.subtype == 3:
        if len(port.identifier) != 6 or port.identifier == bytes(6) or port.identifier[0] & 1:
            return None
        mac = ":".join(f"{part:02X}" for part in port.identifier)
        condition = func.upper(NetworkInterface.mac_address) == mac
    else:
        return None
    # Include stale matches when detecting ambiguity; never pick a newer
    # duplicate over another port whose identity is uncertain.
    matches = db.scalars(select(NetworkInterface).where(
        NetworkInterface.device_id == device_id,
        NetworkInterface.collector == "snmp",
        condition,
    ).limit(2)).all()
    if len(matches) != 1 or matches[0].last_seen < fresh_after:
        return None
    if port.subtype == 5 and matches[0].name == f"ifIndex-{matches[0].interface_key}":
        return None
    return matches[0]


def resolve_remote_device(
    db: Session, source_device_id: int, neighbor: Neighbor, *, fresh_after: datetime,
) -> int | None:
    """Require a unique globally administered chassis MAC in device inventory.

    Advertised management IP may corroborate a match, never establish one.
    LLDP advertisements are evidence, not cryptographic device identity.
    """
    if fresh_after.tzinfo is None or fresh_after.utcoffset() is None:
        raise ValueError("Freshness cutoff must be timezone-aware")
    if not neighbor.remote_chassis_id.startswith("mac:"):
        return None
    mac = neighbor.remote_chassis_id[4:]
    if not _MAC.fullmatch(mac):
        return None
    if int(mac[:2], 16) & 3 or mac.upper() == "00:00:00:00:00:00":
        return None
    matches = db.scalars(select(Device).where(
        func.upper(Device.mac_address) == mac.upper(),
    ).limit(2)).all()
    if len(matches) != 1:
        return None
    device = matches[0]
    if device.id == source_device_id or device.last_seen < fresh_after:
        return None
    if (neighbor.remote_management_address is not None
            and neighbor.remote_management_address != device.ip_address):
        return None
    conflict = db.scalar(select(IpConflict.id).where(
        IpConflict.ip_address == device.ip_address,
        IpConflict.status != "resolved",
    ).limit(1))
    if conflict is not None:
        return None
    return device.id
