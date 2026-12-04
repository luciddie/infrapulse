"""Bounded read-only LLDP table collection."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from app.services.snmp.config import SnmpConfig
from app.services.snmp.transport import SnmpFailure, open_transport
from app.services.lldp.oids import LOCAL_OIDS, REMOTE_OIDS, REMOTE_MANAGEMENT_OID
from app.services.lldp.normalizer import Neighbor, normalize_neighbors


@dataclass(frozen=True)
class LldpResult:
    started_at: datetime
    finished_at: datetime
    outcome: Literal["success", "partial", "error"]
    error_code: str | None
    neighbors: tuple[Neighbor, ...]


async def collect_neighbors(config: SnmpConfig, target: str) -> LldpResult:
    config.authorize_target(target)
    started = datetime.now(timezone.utc)
    neighbors = ()
    outcome = "error"
    code = None
    try:
        async with open_transport(config, target) as transport:
            local = {name: await transport.walk_lldp(oid)
                     for name, oid in LOCAL_OIDS.items()}
            remote = {name: await transport.walk_lldp(oid)
                      for name, oid in REMOTE_OIDS.items()}
            management = await transport.walk_lldp(REMOTE_MANAGEMENT_OID)
        normalized = normalize_neighbors(local, remote, management,
                                         max_rows=config.max_rows)
        neighbors = normalized.neighbors
        if not local["lldpLocPortId"]:
            code = "unsupported"
        elif normalized.rejected:
            outcome, code = "partial", "protocol"
        else:
            outcome = "success"
    except SnmpFailure as exc:
        code = str(exc) if str(exc) in (
            "timeout", "authentication", "transport", "protocol", "limit", "unsupported"
        ) else "transport"
    except ValueError:
        code = "protocol"
    return LldpResult(started, datetime.now(timezone.utc), outcome, code, neighbors)
