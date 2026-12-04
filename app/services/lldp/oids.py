"""Legacy IEEE LLDP-MIB table columns and index shapes."""
from types import MappingProxyType

LOCAL_OIDS = MappingProxyType({
    "lldpLocPortIdSubtype": "1.0.8802.1.1.2.1.3.7.1.2",
    "lldpLocPortId": "1.0.8802.1.1.2.1.3.7.1.3",
    "lldpLocPortDesc": "1.0.8802.1.1.2.1.3.7.1.4",
})

REMOTE_OIDS = MappingProxyType({
    "lldpRemChassisIdSubtype": "1.0.8802.1.1.2.1.4.1.1.4",
    "lldpRemChassisId": "1.0.8802.1.1.2.1.4.1.1.5",
    "lldpRemPortIdSubtype": "1.0.8802.1.1.2.1.4.1.1.6",
    "lldpRemPortId": "1.0.8802.1.1.2.1.4.1.1.7",
    "lldpRemPortDesc": "1.0.8802.1.1.2.1.4.1.1.8",
    "lldpRemSysName": "1.0.8802.1.1.2.1.4.1.1.9",
    "lldpRemSysDesc": "1.0.8802.1.1.2.1.4.1.1.10",
})

# Remote management-address indexes include address subtype and octets.
# The readable interface subtype column provides evidence for these indexes.
REMOTE_MANAGEMENT_OID = "1.0.8802.1.1.2.1.4.2.1.3"
