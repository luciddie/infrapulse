"""Scale and pagination performance tests for 500, 1000, and 5000 synthetic devices."""

import time

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device


def test_scale_pagination_summary_and_freshness_up_to_5000_devices():
    client = TestClient(app)

    for target_count in (500, 1000, 5000):
        with SessionLocal() as db:
            existing = db.query(Device).count()
            to_add = target_count - existing
            if to_add > 0:
                batch = []
                for idx in range(existing, target_count):
                    b2 = (idx // 65025) % 254 + 1
                    b3 = (idx // 254) % 254 + 1
                    b4 = idx % 254 + 1
                    batch.append(
                        Device(
                            ip_address=f"10.{b2}.{b3}.{b4}",
                            mac_address=f"02:00:{b2:02x}:{b3:02x}:{b4:02x}:01",
                            hostname=f"scale-node-{idx:04d}",
                            vendor="SyntheticLab",
                            category="Access Point" if idx % 3 == 0 else "IP Phone",
                            status="online" if idx % 5 != 0 else "offline",
                        )
                    )
                db.bulk_save_objects(batch)
                db.commit()

        t0 = time.monotonic()
        page_resp = client.get("/api/devices?limit=24&offset=48&sort=ip&direction=asc")
        assert page_resp.status_code == 200
        page_data = page_resp.json()
        assert page_data["total"] == target_count
        assert len(page_data["devices"]) == 24

        sum_resp = client.get("/api/devices/summary")
        assert sum_resp.status_code == 200
        assert sum_resp.json()["total"] == target_count

        search_resp = client.get(f"/api/devices?q=scale-node-{target_count - 1:04d}&limit=24")
        assert search_resp.status_code == 200
        assert search_resp.json()["total"] == 1

        fresh_resp = client.get("/api/monitoring-policies/freshness?limit=500")
        assert fresh_resp.status_code == 200
        assert len(fresh_resp.json()["devices"]) == 500
        elapsed = time.monotonic() - t0
        assert elapsed < 10.0, f"Scale queries at {target_count} devices took {elapsed:.2f}s"
