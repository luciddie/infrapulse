"""Collect a bounded snapshot without database writes or automatic discovery."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from app.services.snmp.config import SnmpConfig
from app.services.snmp.normalizer import InterfaceObservation, normalize_interfaces, _text, _number
from app.services.snmp.oids import SYSTEM_OIDS, INTERFACE_OIDS
from app.services.snmp.transport import SnmpFailure, open_transport

# Counters and interface type are intentionally deferred until their storage exists.
COLUMNS = ("ifDescr", "ifName", "ifAlias", "ifPhysAddress", "ifAdminStatus",
           "ifOperStatus", "ifSpeed", "ifHighSpeed")
REQUIRED_COLUMNS = ("ifAdminStatus", "ifOperStatus")
ERROR_CODES = frozenset(("timeout", "authentication", "transport", "protocol", "limit", "unsupported"))


@dataclass(frozen=True)
class SystemObservation:
    name: str | None
    description: str | None
    object_id: str | None
    uptime_ticks: int | None


@dataclass(frozen=True)
class DiscoveryResult:
    started_at: datetime
    finished_at: datetime
    outcome: Literal["success", "partial", "error"]
    error_code: str | None
    system: SystemObservation
    interfaces: tuple[InterfaceObservation, ...]


async def collect(config: SnmpConfig, target: str) -> DiscoveryResult:
    """Collect one authorized target; never return incomplete interface rows."""
    config.authorize_target(target)
    started = datetime.now(timezone.utc)
    system = {}
    columns = {}
    error_code = None
    complete = False
    try:
        async with open_transport(config, target) as transport:
            for name, oid in SYSTEM_OIDS.items():
                system[name] = await transport.get(oid)
            for name in COLUMNS:
                columns[name] = await transport.walk(INTERFACE_OIDS[name])
            complete = True
    except SnmpFailure as exc:
        code = str(exc)
        error_code = code if code in ERROR_CODES else "transport"

    interfaces = ()
    if complete:
        try:
            rows = normalize_interfaces(columns, max_interfaces=config.max_rows)
            # Do not overwrite existing port state with unknown values from sparse
            # or inconsistent required status columns.
            valid = []
            for row in rows:
                index = int(row.interface_key)
                if (any(index not in columns[name] for name in REQUIRED_COLUMNS)
                        or row.admin_status == "unknown"
                        or type(columns["ifOperStatus"][index]) is not int
                        or not 1 <= columns["ifOperStatus"][index] <= 7):
                    error_code = "protocol"
                    continue
                valid.append(row)
            interfaces = tuple(valid)
            if not rows:
                # Empty/unsupported IF-MIB is not evidence that ports disappeared.
                error_code = "unsupported"
        except ValueError:
            error_code = "limit"
    info = SystemObservation(
        name=_text(system.get("sysName"), 255),
        description=_text(system.get("sysDescr"), 512),
        object_id=_text(system.get("sysObjectID"), 255),
        uptime_ticks=_number(system.get("sysUpTime"), 4294967295),
    )
    if error_code is None:
        outcome = "success"
    elif interfaces or any(value is not None for value in system.values()):
        outcome = "partial"
    else:
        outcome = "error"
    return DiscoveryResult(started, datetime.now(timezone.utc), outcome,
                           error_code, info, interfaces)
