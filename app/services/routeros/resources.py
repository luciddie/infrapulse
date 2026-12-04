"""Normalize RouterOS system resource and identity responses."""
import re
from dataclasses import dataclass

from app.services.routeros.client import RouterOsClient, RouterOsFailure

_UPTIME = re.compile(r"(?:(\d{1,8})w)?(?:(\d{1,8})d)?(?:(\d{1,8})h)?(?:(\d{1,8})m)?(?:(\d{1,8})s)?")
_CLOCK = re.compile(r"(?:(\d{1,8})w)?(?:(\d{1,8})d)?(\d{1,8}):([0-5]\d):([0-5]\d)")
_MAX_INT = 2**63 - 1


@dataclass(frozen=True)
class SystemResources:
    identity: str | None
    version: str | None
    board_name: str | None
    architecture_name: str | None
    uptime_seconds: int | None
    cpu_load_percent: int | None
    total_memory_bytes: int | None
    free_memory_bytes: int | None
    used_memory_bytes: int | None

    @property
    def memory_used_percent(self) -> float | None:
        if self.used_memory_bytes is None or not self.total_memory_bytes:
            return None
        return round(100 * self.used_memory_bytes / self.total_memory_bytes, 2)


def text_value(value: object, limit: int = 255) -> str | None:
    if not isinstance(value, str):
        return None
    return "".join(ch for ch in value if ch.isprintable()).strip()[:limit] or None


def uint_value(value: object, maximum: int = _MAX_INT) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        number = int(value)
    else:
        return None
    return number if 0 <= number <= maximum else None


def parse_uptime(value: object) -> int | None:
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    match = _UPTIME.fullmatch(value) or _CLOCK.fullmatch(value)
    if match is None or not any(part is not None for part in match.groups()):
        return None
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return weeks * 604800 + days * 86400 + hours * 3600 + minutes * 60 + seconds


def normalize_resources(system: dict, identity: dict) -> SystemResources:
    total = uint_value(system.get("total-memory"))
    free = uint_value(system.get("free-memory"))
    if total == 0:
        total = None
    if total is not None and free is not None and free > total:
        free = None
    used = total - free if total is not None and free is not None else None
    return SystemResources(
        identity=text_value(identity.get("name")),
        version=text_value(system.get("version")),
        board_name=text_value(system.get("board-name")),
        architecture_name=text_value(system.get("architecture-name")),
        uptime_seconds=parse_uptime(system.get("uptime")),
        cpu_load_percent=uint_value(system.get("cpu-load"), 100),
        total_memory_bytes=total,
        free_memory_bytes=free,
        used_memory_bytes=used,
    )


async def collect_resources(client: RouterOsClient) -> SystemResources:
    system = await client.read("system")
    identity = await client.read("identity")
    if len(system) != 1 or len(identity) != 1:
        raise RouterOsFailure("protocol")
    result = normalize_resources(system[0], identity[0])
    if result.version is None or result.identity is None:
        raise RouterOsFailure("protocol")
    return result
