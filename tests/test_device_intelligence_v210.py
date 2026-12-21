"""Tests for v2.1.0 Stage 3: Device Intelligence, provenance separation, and CSV metadata import."""

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.repositories.devices import upsert_device


def test_device_intelligence_provenance_csv_import_and_rediscovery():
    client = TestClient(app)

    with SessionLocal() as db:
        dev = Device(
            ip_address="192.0.2.55",
            mac_address="aa:bb:cc:dd:ee:55",
            hostname="sw-core-lab",
            vendor="ORIGO",
            status="online",
        )
        db.add(dev)
        db.commit()
        db.refresh(dev)
        dev_id = dev.id

    csv_body = (
        "ip_address,display_name,category,site,location,floor,zone,asset_tag,tags,group\n"
        "192.0.2.55,Core Lab Switch,Managed Switch,Lab HQ,Rack A1,Floor 2,Core,AST-55,critical;uplink,Core Switches\n"
        "192.0.2.250,Missing Host,Server,Lab HQ,Rack Z,Floor 1,DMZ,AST-250,test,Missing\n"
    )
    imp = client.post("/api/devices/import-csv", json={"csv": csv_body})
    assert imp.status_code == 200
    data = imp.json()
    assert data["processed"] == 2
    assert data["updated"] == 1
    assert data["skipped"] == 1
    assert data["not_found"] == ["192.0.2.250"]

    # Re-discovering the same device must preserve manual metadata
    with SessionLocal() as db:
        upsert_device(
            db,
            {
                "ip": "192.0.2.55",
                "hostname": "sw-core-lab-new",
                "vendor": "ORIGO",
                "mac": "aa:bb:cc:dd:ee:55",
                "status": "online",
            },
        )
        db.commit()

    intel = client.get(f"/api/devices/{dev_id}/intelligence")
    assert intel.status_code == 200
    body = intel.json()
    assert body["provenance"]["auto_fields"]["hostname"] == "sw-core-lab-new"
    assert body["provenance"]["manual_fields"]["display_name"] == "Core Lab Switch"
    assert body["provenance"]["manual_fields"]["floor"] == "Floor 2"
    assert body["provenance"]["manual_override_active"] is True
    assert set(body["tags"]) == {"critical", "uplink"}
    assert body["groups"][0]["name"] == "Core Switches"
    assert body["discovery_summary"]["audit_entries"] >= 1
