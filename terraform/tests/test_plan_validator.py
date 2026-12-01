#!/usr/bin/env python3
"""Unit tests for terraform/tests/validate_plan.py."""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_plan  # noqa: E402


def make_plan(actions_map: dict[str, list[str]], project: str = "infrapulse-terraform", env: str = "local") -> dict:
    labels = [
        {"label": "managed_by", "value": "terraform"},
        {"label": "project", "value": project},
        {"label": "environment", "value": env},
        {"label": "stage", "value": "16"},
    ]
    specs = [
        ("module.docker_infrastructure.docker_network.this", "docker_network", f"{project}_net"),
        ('module.docker_infrastructure.docker_volume.this["postgres"]', "docker_volume", f"{project}_postgres_data"),
        ('module.docker_infrastructure.docker_volume.this["prometheus"]', "docker_volume", f"{project}_prometheus_data"),
        ('module.docker_infrastructure.docker_volume.this["grafana"]', "docker_volume", f"{project}_grafana_data"),
        ('module.docker_infrastructure.docker_volume.this["alertmanager"]', "docker_volume", f"{project}_alertmanager_data"),
    ]
    rcs = []
    for addr, rtype, rname in specs:
        acts = actions_map[addr]
        drv = "bridge" if rtype == "docker_network" else "local"
        vals = {"name": rname, "driver": drv, "labels": copy.deepcopy(labels)}
        rcs.append(
            {
                "address": addr,
                "type": rtype,
                "provider_name": "registry.terraform.io/kreuzwerker/docker",
                "change": {
                    "actions": acts,
                    "before": vals if acts == ["delete"] else None,
                    "after": None if acts == ["delete"] else vals,
                },
            }
        )
    return {"resource_changes": rcs}


def expect_fail(fn) -> None:
    try:
        fn()
    except SystemExit:
        return
    raise AssertionError("Expected SystemExit, but validation succeeded")


def main() -> int:
    addrs = sorted(validate_plan.expected_addresses())
    passed = 0

    # 1-4: Positive modes (initial, noop, drift-recovery, destroy)
    validate_plan.validate_plan_data(make_plan({a: ["create"] for a in addrs}), "initial", "infrapulse-terraform", "local")
    passed += 1
    validate_plan.validate_plan_data(make_plan({a: ["no-op"] for a in addrs}), "noop", "infrapulse-terraform", "local")
    passed += 1
    drift_acts = {a: ["no-op"] for a in addrs}
    drift_acts["module.docker_infrastructure.docker_network.this"] = ["create"]
    validate_plan.validate_plan_data(make_plan(drift_acts), "drift-recovery", "infrapulse-terraform", "local")
    passed += 1
    validate_plan.validate_plan_data(make_plan({a: ["delete"] for a in addrs}), "destroy", "infrapulse-terraform", "local")
    passed += 1

    # 5. Protected project name rejected
    expect_fail(lambda: validate_plan.validate_plan_data(make_plan({a: ["create"] for a in addrs}, project="infrapulse"), "initial", "infrapulse", "local"))
    passed += 1

    # 6. Unexpected delete during initial apply rejected
    bad_acts = {a: ["create"] for a in addrs}
    bad_acts["module.docker_infrastructure.docker_network.this"] = ["delete", "create"]
    expect_fail(lambda: validate_plan.validate_plan_data(make_plan(bad_acts), "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 7. Unexpected resource address rejected
    p_extra = make_plan({a: ["create"] for a in addrs})
    p_extra["resource_changes"].append({"address": "docker_container.rogue", "type": "docker_container", "provider_name": "registry.terraform.io/kreuzwerker/docker", "change": {"actions": ["create"], "after": {}}})
    expect_fail(lambda: validate_plan.validate_plan_data(p_extra, "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 8. Missing ownership label rejected
    p_lbl = make_plan({a: ["create"] for a in addrs})
    p_lbl["resource_changes"][0]["change"]["after"]["labels"] = []
    expect_fail(lambda: validate_plan.validate_plan_data(p_lbl, "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 9. Unauthorized volume change during drift-recovery rejected
    bad_drift = copy.deepcopy(drift_acts)
    bad_drift['module.docker_infrastructure.docker_volume.this["postgres"]'] = ["delete"]
    expect_fail(lambda: validate_plan.validate_plan_data(make_plan(bad_drift), "drift-recovery", "infrapulse-terraform", "local"))
    passed += 1

    # 10. Duplicate resource address rejected
    p_dup = make_plan({a: ["create"] for a in addrs})
    p_dup["resource_changes"].append(copy.deepcopy(p_dup["resource_changes"][0]))
    expect_fail(lambda: validate_plan.validate_plan_data(p_dup, "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 11. Invalid project/environment pairing rejected
    expect_fail(lambda: validate_plan.validate_plan_data(make_plan({a: ["create"] for a in addrs}, project="infrapulse-terraform", env="ci"), "initial", "infrapulse-terraform", "ci"))
    passed += 1

    # 12. Errored plan rejected
    p_err = make_plan({a: ["create"] for a in addrs})
    p_err["errored"] = True
    expect_fail(lambda: validate_plan.validate_plan_data(p_err, "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 13. Unknown critical attribute rejected
    p_unk = make_plan({a: ["create"] for a in addrs})
    p_unk["resource_changes"][0]["change"]["after_unknown"] = {"name": True}
    expect_fail(lambda: validate_plan.validate_plan_data(p_unk, "initial", "infrapulse-terraform", "local"))
    passed += 1

    # 14. Unexpected volume driver_opts rejected
    p_opts = make_plan({a: ["create"] for a in addrs})
    p_opts["resource_changes"][1]["change"]["after"]["driver_opts"] = {"type": "none", "o": "bind", "device": "/etc"}
    expect_fail(lambda: validate_plan.validate_plan_data(p_opts, "initial", "infrapulse-terraform", "local"))
    passed += 1

    print(f"PLAN_VALIDATOR_TESTS_OK: total={passed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
