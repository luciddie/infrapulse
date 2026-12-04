import json

import pytest

from app.config import settings
from app.services.collection_profiles import load_profiles, resolve_profiles


UID = "12345678-1234-4234-8234-123456789abc"
REF = "INFRAPULSE_COLLECTION_SECRET_LAB"


def target(**changes):
    result = dict(device_uid=UID, expected_ip="192.0.2.10", collector="snmp",
                  secret_ref=REF, interval_seconds=300)
    result.update(changes)
    return result


def profiles(*targets, enabled=True):
    return load_profiles(json.dumps(dict(enabled=enabled, targets=targets)))


def test_disabled_never_resolves_secrets():
    assert resolve_profiles(profiles(target(), enabled=False), {}) == ()


@pytest.mark.parametrize("changes", [
    {"secret_ref": "POSTGRES_PASSWORD"},
    {"interval_seconds": 59},
    {"interval_seconds": 86401},
    {"expected_ip": "localhost"},
    {"device_uid": "invalid"},
    {"collector": "ssh"},
    {"unexpected": True},
])
def test_invalid_target(changes):
    with pytest.raises(ValueError, match="Invalid collection profiles"):
        profiles(target(**changes))


def test_duplicate_and_conflicting_targets():
    with pytest.raises(ValueError):
        profiles(target(), target())
    with pytest.raises(ValueError):
        profiles(target(), target(device_uid="22345678-1234-4234-8234-123456789abc"))
    with pytest.raises(ValueError):
        profiles()
    with pytest.raises(ValueError):
        profiles(*[target(expected_ip=f"192.0.2.{i}") for i in range(1, 34)])


def test_resolve_snmp(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    secret = json.dumps(dict(enabled=True, allowed_networks=["192.0.2.0/24"],
                             username="fixture", auth_key="fixture-auth", priv_key="fixture-priv"))
    result = resolve_profiles(profiles(target()), {REF: secret})
    assert result[0][1].enabled
    assert "fixture-auth" not in repr(result)
    with pytest.raises(ValueError, match="Invalid or unauthorized collector configuration"):
        resolve_profiles(profiles(target(expected_ip="198.51.100.10")), {REF: secret})


def test_invalid_secret_is_sanitized():
    with pytest.raises(ValueError) as error:
        resolve_profiles(profiles(target()), {REF: "sensitive-invalid-input"})
    assert str(error.value) == "Invalid or unauthorized collector configuration"
    with pytest.raises(ValueError):
        resolve_profiles(profiles(target()), {})
