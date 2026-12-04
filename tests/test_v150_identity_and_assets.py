"""Tests for v1.5.0 device identity (MAC-assisted, IP history, conflicts) and asset management."""

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.repositories.devices import upsert_device

client = TestClient(app)


def test_dhcp_ip_change_preserves_device_uid_and_ip_history(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_auth_enabled", False)

    with SessionLocal() as db:
        dev1 = upsert_device(
            db,
            {"ip": "192.0.2.10", "mac": "00:11:22:33:44:55", "hostname": "switch-a", "vendor": "Cisco"},
        )
        db.commit()
        orig_id = dev1.id
        orig_uid = str(dev1.device_uid)

    # Operator sets metadata on the device
    patch = client.patch(f"/api/devices/{orig_id}", json={"site": "HQ", "location": "Bldg-1", "floor": "2", "zone": "IDF-A"})
    assert patch.status_code == 200
    assert patch.json()["device_uid"] == orig_uid

    # Device receives a new DHCP IP with the same globally-administered MAC
    with SessionLocal() as db:
        dev2 = upsert_device(
            db,
            {"ip": "192.0.2.25", "mac": "00:11:22:33:44:55", "hostname": "switch-a", "vendor": "Cisco"},
        )
        db.commit()
        assert dev2.id == orig_id
        assert str(dev2.device_uid) == orig_uid
        assert dev2.ip_address == "192.0.2.25"
        assert dev2.site == "HQ"

    hist = client.get(f"/api/devices/{orig_id}/ip-history")
    assert hist.status_code == 200
    entries = hist.json()["entries"]
    assert len(entries) == 2
    assert entries[0]["ip_address"] == "192.0.2.25"
    assert entries[0]["is_current"] is True
    assert entries[1]["ip_address"] == "192.0.2.10"
    assert entries[1]["is_current"] is False


def test_laa_and_missing_mac_never_auto_merge():
    with SessionLocal() as db:
        d1 = upsert_device(db, {"ip": "192.0.2.30", "mac": "02:aa:bb:cc:dd:01", "hostname": "vm-1"})
        d2 = upsert_device(db, {"ip": "192.0.2.31", "mac": "02:aa:bb:cc:dd:01", "hostname": "vm-2"})
        d3 = upsert_device(db, {"ip": "192.0.2.32", "mac": None, "hostname": "nomac-1"})
        d4 = upsert_device(db, {"ip": "192.0.2.33", "mac": None, "hostname": "nomac-2"})
        db.commit()
        assert len({d1.id, d2.id, d3.id, d4.id}) == 4
        assert len({d1.device_uid, d2.device_uid, d3.device_uid, d4.device_uid}) == 4


def test_ip_conflict_detected_on_mac_change_for_same_ip(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_auth_enabled", False)

    with SessionLocal() as db:
        upsert_device(db, {"ip": "192.0.2.40", "mac": "00:11:22:33:44:01", "hostname": "host-1"})
        upsert_device(db, {"ip": "192.0.2.40", "mac": "00:11:22:33:44:02", "hostname": "host-2"})
        db.commit()

    resp = client.get("/api/ip-conflicts")
    assert resp.status_code == 200
    conflicts = resp.json()["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["ip_address"] == "192.0.2.40"
    assert set(conflicts[0]["observed_macs"]) == {"00:11:22:33:44:01", "00:11:22:33:44:02"}


def test_asset_groups_tags_bulk_and_report(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_auth_enabled", False)

    with SessionLocal() as db:
        d1 = upsert_device(db, {"ip": "192.0.2.50", "hostname": "core-sw"})
        d2 = upsert_device(db, {"ip": "192.0.2.51", "hostname": "edge-ap"})
        db.commit()
        id1, id2 = d1.id, d2.id

    grp = client.post("/api/groups", json={"name": "Core Switches", "description": "Core infra"})
    assert grp.status_code == 201
    gid = grp.json()["id"]

    # Bulk update requires confirm=true
    denied = client.post(
        "/api/devices/bulk",
        json={"confirm": False, "device_ids": [id1, id2], "group_id": gid},
    )
    assert denied.status_code == 400

    ok = client.post(
        "/api/devices/bulk",
        json={
            "confirm": True,
            "device_ids": [id1, id2],
            "group_id": gid,
            "add_tags": ["critical", "rack-a"],
            "category": "network",
            "site": "Campus-1",
            "location": "Main",
            "floor": "1",
            "zone": "MDF",
        },
    )
    assert ok.status_code == 200
    assert ok.json()["updated"] == 2

    filtered = client.get(f"/api/devices?site=Campus-1&tag=critical&group_id={gid}")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 2
    assert "critical" in filtered.json()["devices"][0]["tags"]
    assert filtered.json()["devices"][0]["groups"][0]["name"] == "Core Switches"

    report = client.get("/api/inventory/report")
    assert report.status_code == 200
    r = report.json()
    assert r["total_devices"] == 2
    assert any(item["site"] == "Campus-1" and item["count"] == 2 for item in r["by_site"])
    assert any(item["name"] == "Core Switches" and item["count"] == 2 for item in r["by_group"])


def test_raw_sql_insert_generates_unique_device_uids():
    from sqlalchemy import text

    with SessionLocal() as db:
        rows = db.execute(text(
            "INSERT INTO devices (ip_address, status) "
            "VALUES ('192.0.2.90', 'online'), ('192.0.2.91', 'online') "
            "RETURNING device_uid"
        )).scalars().all()
        assert len(rows) == 2
        assert all(rows)
        assert rows[0] != rows[1]
        db.commit()
