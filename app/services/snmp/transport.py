"""Bounded, read-only SNMPv3 transport for one target per session."""
import asyncio
from contextlib import asynccontextmanager, aclosing

from app.services.snmp.config import SnmpConfig
from app.services.snmp.oids import SYSTEM_OIDS, INTERFACE_OIDS
from app.services.lldp.oids import LOCAL_OIDS, REMOTE_OIDS, REMOTE_MANAGEMENT_OID


class SnmpFailure(Exception):
    """Sanitized failure; never expose raw library exceptions."""


@asynccontextmanager
async def open_transport(config: SnmpConfig, target: str):
    address = config.authorize_target(target)
    from pysnmp.hlapi.v3arch import asyncio as snmp

    engine = None
    try:
        async with asyncio.timeout(config.deadline_seconds):
            engine = snmp.SnmpEngine()
            auth = snmp.UsmUserData(
                config.username.get_secret_value(),
                config.auth_key.get_secret_value(),
                config.priv_key.get_secret_value(),
                authProtocol=snmp.USM_AUTH_HMAC192_SHA256,
                privProtocol=snmp.USM_PRIV_CFB128_AES,
            )
            peer = await snmp.UdpTransportTarget.create(
                (str(address), config.port), timeout=config.timeout_seconds, retries=0,
            )
            yield SnmpTransport(snmp, engine, auth, peer, config.max_rows)
    except TimeoutError:
        raise SnmpFailure("timeout") from None
    except SnmpFailure:
        raise
    finally:
        if engine is not None:
            engine.close_dispatcher()


class SnmpTransport:
    def __init__(self, snmp, engine, auth, peer, max_rows):
        self._snmp = snmp
        self._engine = engine
        self._auth = auth
        self._peer = peer
        self._max_rows = max_rows

    def _object(self, oid):
        return self._snmp.ObjectType(self._snmp.ObjectIdentity(oid))

    def _args(self):
        return (self._engine, self._auth, self._peer, self._snmp.ContextData())

    @staticmethod
    def _check(error, status):
        if error:
            from pysnmp.proto import errind
            if isinstance(error, errind.RequestTimedOut):
                raise SnmpFailure("timeout")
            raise SnmpFailure("protocol")
        if status:
            raise SnmpFailure("protocol")

    @staticmethod
    def _value(value):
        from pysnmp.proto.rfc1905 import NoSuchObject, NoSuchInstance, EndOfMibView
        from pyasn1.type.univ import Integer, OctetString, ObjectIdentifier
        if isinstance(value, (NoSuchObject, NoSuchInstance, EndOfMibView)):
            return None
        if isinstance(value, Integer):
            return int(value)
        if isinstance(value, OctetString):
            raw = value.asOctets()
            if len(raw) > 4096:
                raise SnmpFailure("limit")
            return raw
        if isinstance(value, ObjectIdentifier):
            return ".".join(str(part) for part in value)
        raise SnmpFailure("protocol")

    async def get(self, oid: str):
        if oid not in SYSTEM_OIDS.values():
            raise SnmpFailure("unsupported")
        try:
            error, status, _, bindings = await self._snmp.get_cmd(
                *self._args(), self._object(oid), lookupMib=False,
            )
            self._check(error, status)
            if len(bindings) != 1:
                raise SnmpFailure("protocol")
            name, value = bindings[0]
            if tuple(name) != tuple(map(int, oid.split("."))):
                raise SnmpFailure("protocol")
            return self._value(value)
        except SnmpFailure:
            raise
        except Exception:
            raise SnmpFailure("transport") from None

    async def walk(self, oid: str) -> dict[int, object]:
        if oid not in INTERFACE_OIDS.values():
            raise SnmpFailure("unsupported")
        rows = await self._walk_indexed(oid, "interface")
        return {key[0]: value for key, value in rows.items()}

    async def walk_lldp(self, oid: str) -> dict[tuple[int, ...], object]:
        if oid in LOCAL_OIDS.values():
            shape = "local"
        elif oid in REMOTE_OIDS.values():
            shape = "remote"
        elif oid == REMOTE_MANAGEMENT_OID:
            shape = "management"
        else:
            raise SnmpFailure("unsupported")
        return await self._walk_indexed(oid, shape)

    @staticmethod
    def _valid_index(index, shape):
        if any(type(part) is not int or not 0 <= part <= 4294967295 for part in index):
            return False
        if shape in ("local", "interface"):
            return len(index) == 1 and 1 <= index[0] <= 2147483647
        if shape == "remote":
            return len(index) == 3 and all(1 <= part <= 2147483647 for part in index[1:])
        if shape == "management":
            return (len(index) >= 6 and 1 <= index[1] <= 2147483647
                    and 1 <= index[2] <= 2147483647
                    and 1 <= index[4] <= 31 and len(index) == 5 + index[4]
                    and all(part <= 255 for part in index[5:]))
        return False

    async def _walk_indexed(self, oid: str, shape: str) -> dict[tuple[int, ...], object]:
        prefix = tuple(map(int, oid.split(".")))
        rows = {}
        previous = prefix
        try:
            async with aclosing(self._snmp.walk_cmd(
                *self._args(), self._object(oid), lookupMib=False,
                lexicographicMode=False, maxRows=self._max_rows + 1,
                maxCalls=self._max_rows + 2,
            )) as stream:
                async for error, status, _, bindings in stream:
                    self._check(error, status)
                    for name, value in bindings:
                        key = tuple(name)
                        if key[:len(prefix)] != prefix:
                            return rows
                        normalized = self._value(value)
                        if normalized is None:
                            return rows
                        index = key[len(prefix):]
                        if key <= previous or not self._valid_index(index, shape):
                            raise SnmpFailure("protocol")
                        if len(rows) >= self._max_rows:
                            raise SnmpFailure("limit")
                        rows[index] = normalized
                        previous = key
            return rows
        except SnmpFailure:
            raise
        except Exception:
            raise SnmpFailure("transport") from None
