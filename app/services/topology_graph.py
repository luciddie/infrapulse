"""Conservative projection of directed LLDP evidence into port-level links."""
from collections import defaultdict
from datetime import datetime


def _port_tokens(interface):
    tokens = set()
    name = interface.name
    if name and name != f"ifIndex-{interface.interface_key}" and name.isprintable():
        tokens.add("type5:hex:" + name.encode("utf-8").hex())
    if interface.mac_address:
        tokens.add("mac:" + interface.mac_address.upper())
    return tokens


def project_links(rows, now: datetime) -> list[dict]:
    """Pair only unique reciprocal port observations within the supplied snapshot.

    Input rows are (NeighborObservation, NetworkInterface). Missing reverse
    evidence is not proof of a disconnected port. Stale rows never corroborate.
    """
    rows = sorted(rows, key=lambda pair: pair[0].id)
    by_direction = defaultdict(list)
    for observation, interface in rows:
        if (observation.protocol == "lldp" and observation.expires_at > now
                and observation.remote_device_id is not None
                and observation.remote_device_id != interface.device_id):
            by_direction[(interface.device_id, observation.remote_device_id,
                          observation.remote_port_id)].append((observation, interface))

    def candidates(observation, interface):
        matches = {}
        if observation.protocol != "lldp" or observation.expires_at <= now:
            return matches
        if observation.remote_device_id in (None, interface.device_id):
            return matches
        for token in _port_tokens(interface):
            for reverse, remote_interface in by_direction.get(
                    (observation.remote_device_id, interface.device_id, token), ()):
                if observation.remote_port_id in _port_tokens(remote_interface):
                    matches[reverse.id] = (reverse, remote_interface)
        return matches

    consumed = set()
    links = []
    for observation, interface in rows:
        if observation.id in consumed:
            continue
        reverse_matches = candidates(observation, interface)
        reverse = None
        remote_interface = None
        if len(reverse_matches) == 1:
            candidate, candidate_interface = next(iter(reverse_matches.values()))
            reciprocal = candidates(candidate, candidate_interface)
            if set(reciprocal) == {observation.id}:
                reverse, remote_interface = candidate, candidate_interface
        evidence = [observation.id]
        if reverse is not None:
            evidence.append(reverse.id)
            consumed.add(reverse.id)
        consumed.add(observation.id)
        status = ("stale" if observation.expires_at <= now else
                  "unresolved" if observation.remote_device_id is None or
                  observation.remote_device_id == interface.device_id else
                  "corroborated" if reverse is not None else "one_sided")
        links.append({
            "id": "evidence:" + ":".join(str(i) for i in sorted(evidence)),
            "source_device_id": interface.device_id,
            "source_interface_id": interface.id,
            "source_interface": interface.name,
            "target_device_id": observation.remote_device_id,
            "target_interface_id": remote_interface.id if remote_interface else None,
            "target_interface": remote_interface.name if remote_interface else None,
            "remote_chassis_id": observation.remote_chassis_id,
            "remote_port_id": observation.remote_port_id,
            "protocol": observation.protocol,
            "status": status,
            "evidence_ids": sorted(evidence),
            "expires_at": min(observation.expires_at, reverse.expires_at)
                          if reverse is not None else observation.expires_at,
        })
    return links
