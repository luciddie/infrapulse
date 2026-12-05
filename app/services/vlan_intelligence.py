"""Deterministic analysis of validated VLAN inventory observations."""
from collections import defaultdict, Counter

from app.services.routeros.vlan_inventory import RESOURCES, MAX_EXPANDED
from app.services.routeros.client import RouterOsFailure

MODES = ("tagged", "untagged", "current_tagged", "current_untagged")
MAX_FINDINGS = 32768


def analyze_inventory(projection):
    """Accept only the normalized collector projection, never raw REST responses.

    Positive observations are preserved even when other fields are unknown.
    No absence-based conclusion is made from incomplete membership evidence.
    """
    resources = projection["resources"]
    interfaces, bridges, ports, memberships, logical = (resources[r] for r in RESOURCES)
    names = {r["name"] for r in interfaces}
    bridge_names = {r["name"] for r in bridges}
    bridge_counts = Counter(r["name"] for r in bridges)
    bridge_map = {r["name"]: r for r in bridges}
    port_counts = Counter((r["bridge"], r["interface"]) for r in ports)
    cells = defaultdict(set)
    configured = defaultdict(set)
    current = defaultdict(set)
    complete = defaultdict(lambda: True)
    domains = set()
    observed_domains = set()
    findings = set()
    expanded = 0

    def finding(code, bridge=None, interface=None, vid=None):
        findings.add((code, bridge, interface, vid))
        if len(findings) > MAX_FINDINGS:
            raise RouterOsFailure("limit")

    for bridge in bridges:
        if bridge_counts[bridge["name"]] > 1:
            finding("ambiguous_bridge", bridge["name"])
        elif not bridge["vlan_filtering"]:
            finding("vlan_filtering_disabled", bridge["name"])

    for row in memberships:
        bridge = row["bridge"]
        expanded += len(row["vlan_ids"]) * (1 + sum(len(row[m] or ()) for m in MODES))
        if expanded > MAX_EXPANDED:
            raise RouterOsFailure("limit")
        if bridge not in bridge_names:
            finding("unknown_bridge", bridge)
        # Missing flags and membership fields prevent absence-based conclusions.
        # RouterOS may omit disabled on this resource; treat that as unknown.
        if (row["disabled"] is None or row["dynamic"] is None
                or any(row[m] is None for m in MODES)):
            complete[bridge] = False
        for vid in row["vlan_ids"]:
            domains.add((bridge, vid))
            observed_domains.add((bridge, vid))
            for mode in MODES:
                for interface in row[mode] or ():
                    key = (bridge, vid, interface)
                    cells[key].add((mode, row["dynamic"], row["disabled"]))
                    if interface not in names and interface != bridge:
                        finding("unknown_interface", bridge, interface, vid)
                    if row["disabled"] is False:
                        if row["dynamic"] is False and mode in ("tagged", "untagged"):
                            configured[key].add(mode)
                        if mode in ("current_tagged", "current_untagged"):
                            current[key].add(mode)

    untagged = defaultdict(set)
    current_untagged = defaultdict(set)
    for (bridge, vid, interface), modes in configured.items():
        if "untagged" in modes:
            untagged[(bridge, interface)].add(vid)
        if modes == {"tagged", "untagged"}:
            finding("configured_tagged_untagged_overlap", bridge, interface, vid)
    for (bridge, vid, interface), modes in current.items():
        if "current_untagged" in modes:
            current_untagged[(bridge, interface)].add(vid)
        if modes == {"current_tagged", "current_untagged"}:
            finding("current_tagged_untagged_overlap", bridge, interface, vid)

    for port in ports:
        bridge, interface, vid = port["bridge"], port["interface"], port["pvid"]
        key = (bridge, interface)
        domains.add((bridge, vid))
        if bridge not in bridge_names:
            finding("unknown_bridge", bridge)
        if interface not in names:
            finding("unknown_interface", bridge, interface)
        if port_counts[key] > 1:
            finding("ambiguous_bridge_port", bridge, interface)
            continue
        b = bridge_map.get(bridge)
        if (b is None or bridge_counts[bridge] != 1 or b["disabled"]
                or not b["vlan_filtering"] or port["disabled"]
                or port["inactive"] is not False or port["dynamic"] is not False):
            continue
        if len(untagged[key]) > 1:
            finding("multiple_configured_untagged_vlans", bridge, interface)
        if (complete[bridge] and (bridge, vid) in domains
                and vid not in untagged[key] and vid not in current_untagged[key]):
            # Only evaluate a VID with explicit complete row evidence, not just PVID.
            # See observed_domains below.
            if (bridge, vid) in observed_domains:
                finding("pvid_membership_review", bridge, interface, vid)

    for row in logical:
        if row["interface"] not in names and row["interface"] not in bridge_names:
            finding("unknown_vlan_parent", interface=row["name"], vid=row["vlan_id"])

    def order(item):
        return tuple("" if v is None else str(v) for v in item)

    return {
        "domains": [{"bridge": bridge, "vlan_id": vid} for bridge, vid in sorted(domains)],
        "memberships": [
            {"bridge": bridge, "vlan_id": vid, "interface": interface,
             "bridge_cpu": interface == bridge and bridge in bridge_names,
             "evidence": [{"mode": mode, "dynamic": dynamic, "disabled": disabled}
                          for mode, dynamic, disabled in sorted(flags, key=order)]}
            for (bridge, vid, interface), flags in sorted(cells.items())
        ],
        "findings": [{"code": code, "bridge": bridge, "interface": interface, "vlan_id": vid,
                      "severity": "info" if code == "vlan_filtering_disabled" else "review"}
                     for code, bridge, interface, vid in sorted(findings, key=order)],
    }
