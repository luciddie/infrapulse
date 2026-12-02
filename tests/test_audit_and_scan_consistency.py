"""Consistency, integrity, and concurrency tests for scan IDs and device audit history."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device_audit import DeviceAudit
from app.repositories.devices import upsert_device
from app.repositories.scans import complete_scan, create_scan
from app.services.scan_manager import scan_manager

client = TestClient(app)


def test_scan_history_and_results_expose_consistent_ids(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_auth_enabled", False)

    with SessionLocal() as db:
        device = upsert_device(db, {"ip": "192.0.2.55", "hostname": "consistent-host", "vendor": "Lab"})
        scan = create_scan(db, uuid4(), "192.0.2.0/24")
        complete_scan(
            db,
            scan.id,
            [
                {
                    "ip": "192.0.2.55",
                    "mac": None,
                    "hostname": "consistent-host",
                    "vendor": "Lab",
                    "status": "online",
                    "latency_ms": 1.2,
                    "latency_upper_bound_ms": 2.0,
                }
            ],
        )
        db.commit()
        scan_id = str(scan.id)
        device_id = device.id

    history_resp = client.get("/api/scans")
    assert history_resp.status_code == 200
    scan_entry = next(item for item in history_resp.json()["scans"] if item["id"] == scan_id)
    assert scan_entry["scan_id"] == scan_id

    status_resp = client.get(f"/api/scans/{scan_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["id"] == scan_id
    assert status_resp.json()["scan_id"] == scan_id

    results_resp = client.get(f"/api/scans/{scan_id}/results")
    assert results_resp.status_code == 200
    body = results_resp.json()
    assert body["id"] == scan_id
    assert body["scan_id"] == scan_id
    assert body["devices"][0]["device_id"] == device_id

    # Verify manager helper directly as well
    direct = scan_manager.get_scan(scan_id)
    assert direct is not None
    assert direct["results"][0]["device_id"] == device_id


def test_concurrent_device_metadata_updates_preserve_audit_integrity(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_auth_enabled", False)

    with SessionLocal() as db:
        device = upsert_device(db, {"ip": "192.0.2.56", "hostname": "concurrent-host", "vendor": "Lab"})
        db.commit()
        device_id = device.id

    def patch_notes(idx: int) -> int:
        resp = client.patch(f"/api/devices/{device_id}", json={"notes": f"note-{idx}"})
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(patch_notes, range(8)))

    assert all(code == 200 for code in statuses)

    audit_resp = client.get(f"/api/devices/{device_id}/audit?limit=50")
    assert audit_resp.status_code == 200
    audit_body = audit_resp.json()
    assert audit_body["total"] == len(audit_body["entries"])
    assert audit_body["total"] >= 1
    for entry in audit_body["entries"]:
        assert "notes" in entry["changes"]
        assert entry["changes"]["notes"]["before"] != entry["changes"]["notes"]["after"]

    with SessionLocal() as db:
        rows = db.query(DeviceAudit).filter(DeviceAudit.device_id == device_id).all()
        assert len(rows) == audit_body["total"]
