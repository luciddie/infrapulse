from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.services.device_classifier import classify_signals


def test_device_classifier_signals_and_no_model_guess_from_oui():
    fanvil = classify_signals(vendor="Fanvil Technology Co., Ltd.")
    assert fanvil.category == "IP Phone"
    assert fanvil.source == "mac_oui"
    assert fanvil.device_model is None

    cudy = classify_signals(vendor="Shenzhen Cudy Technology Co., Ltd.")
    assert cudy.category == "Access Point"
    assert cudy.device_model is None

    origo = classify_signals(vendor="Guangdong UNIPOE IoT Technology Co.,Ltd.")
    assert origo.category == "Managed Switch"
    assert origo.device_model is None

    mikrotik = classify_signals(
        lldp_sys_descr="MikroTik RouterOS CCR2004-16G-2S+",
        confirmed_model="CCR2004-16G-2S+",
    )
    assert mikrotik.category == "Router"
    assert mikrotik.source == "lldp"
    assert mikrotik.device_model == "CCR2004-16G-2S+"


def test_manual_classification_is_preserved_during_auto_classify():
    with SessionLocal() as db:
        d1 = Device(
            ip_address="192.168.4.90",
            mac_address="00:11:22:33:44:55",
            vendor="Guangdong UNIPOE IoT Technology Co.,Ltd.",
            status="online",
        )
        d2 = Device(
            ip_address="192.168.5.10",
            mac_address="00:11:22:33:44:66",
            vendor="Guangzhou Shiyuan Electronic Technology Company Limited",
            status="online",
        )
        db.add_all([d1, d2])
        db.commit()
        d2_id = d2.id

    client = TestClient(app)

    # Operator manually sets d2 to IoT Device
    man = client.put(
        f"/api/devices/{d2_id}/classification",
        json={"category": "IoT Device", "device_model": "Custom-Panel"},
    )
    assert man.status_code == 200
    assert man.json()["classification_manual"] is True

    # Auto-classify runs across all devices
    res = client.post("/api/devices/classify")
    assert res.status_code == 200
    assert res.json()["skipped_manual"] == 1
    assert res.json()["updated"] == 1

    with SessionLocal() as db:
        refreshed_d1 = db.query(Device).filter(Device.ip_address == "192.168.4.90").one()
        refreshed_d2 = db.get(Device, d2_id)
        assert refreshed_d1.category == "Managed Switch"
        assert refreshed_d2.category == "IoT Device"
        assert refreshed_d2.device_model == "Custom-Panel"


def test_hotel_csv_import_and_mac_based_room_binding():
    with SessionLocal() as db:
        db.add(
            Device(
                ip_address="192.168.7.44",
                mac_address="aa:bb:cc:dd:ee:01",
                vendor="Fanvil Technology Co., Ltd.",
                status="online",
            )
        )
        db.commit()

    csv_body = (
        "hotel,building,section,floor,room_number,zone,role,mac_address,switch_ip,switch_port,notes\n"
        "Cosmos Stay,Main,A,3,305,Guest Room,ip_phone,AA-BB-CC-DD-EE-01,192.168.4.90,Gi1/0/5,Desk phone\n"
        "Cosmos Stay,Main,A,3,305,Guest Room,tv,AA:BB:CC:DD:EE:02,192.168.4.90,Gi1/0/6,Sber TV\n"
    )
    client = TestClient(app)
    imp = client.post("/api/hotel/import", json={"csv_content": csv_body})
    assert imp.status_code == 200
    data = imp.json()
    assert data["rows_processed"] == 2
    assert data["rooms_count"] == 1

    rooms = client.get("/api/hotel/rooms?q=305").json()
    assert rooms["total"] == 1
    room = rooms["rooms"][0]
    assert room["room_number"] == "305"
    assert len(room["devices"]) == 2
    phone = [d for d in room["devices"] if d["role"] == "ip_phone"][0]
    assert phone["ip_address"] == "192.168.7.44"
    assert phone["switch_port"] == "Gi1/0/5"
    tv = [d for d in room["devices"] if d["role"] == "tv"][0]
    assert tv["status"] == "unlinked"
