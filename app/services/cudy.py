"""Cudy C200P controller read-only integration and export ingestion."""

from __future__ import annotations

from datetime import datetime, timezone
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.network_agent import IntegrationSnapshot
from app.repositories.devices import normalize_mac
from app.services.device_classifier import ClassificationResult, apply_classification


class CudyStateStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._aps: list[dict] = []
        self._last_sync: str | None = None
        self._mode: str = "unconfigured"
        self._error: str | None = None

    def reset(self) -> None:
        with self._lock:
            self._aps.clear()
            self._last_sync = None
            self._mode = "unconfigured"
            self._error = None

    def record_import(self, aps: list[dict], db: Session | None = None) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._aps = list(aps)
            self._last_sync = now
            self._mode = "import-only"
            self._error = None
            payload = self.status()
            if db is not None:
                snap = db.get(IntegrationSnapshot, "cudy_c200p")
                if snap is None:
                    db.add(IntegrationSnapshot(key="cudy_c200p", payload_json=payload))
                else:
                    snap.payload_json = payload
                db.flush()
            return payload

    def status(self, db: Session | None = None) -> dict:
        with self._lock:
            if db is not None:
                snap = db.get(IntegrationSnapshot, "cudy_c200p")
                if snap is not None and isinstance(snap.payload_json, dict):
                    return dict(snap.payload_json)
            return {
                "integration": "cudy_c200p",
                "mode": "read_only",
                "connection_status": self._mode,
                "last_successful_sync": self._last_sync,
                "ap_count": len(self._aps),
                "online_aps": sum(1 for a in self._aps if a.get("online")),
                "error_details": self._error,
                "aps": list(self._aps),
            }


cudy_store = CudyStateStore()


def ingest_cudy_export(db: Session, aps_payload: list[dict]) -> dict:
    """Ingest Cudy C200P controller AP export and enrich matching devices by MAC.

    Preserves operator-managed manual metadata and never assumes historical APs are currently online.
    """
    normalized_aps: list[dict] = []
    matched_devices = 0
    enriched_locations = 0

    for item in aps_payload:
        mac = normalize_mac(item.get("mac") or item.get("mac_address"))
        ap_entry = {
            "mac_address": mac,
            "ip_address": item.get("ip") or item.get("ip_address"),
            "name": item.get("name") or item.get("hostname"),
            "model": item.get("model"),
            "firmware": item.get("firmware"),
            "controller_group": item.get("group") or item.get("controller_group"),
            "managed_mode": item.get("managed_mode") or "managed",
            "ssids": item.get("ssids") or [],
            "vlan_id": item.get("vlan_id"),
            "client_isolation": item.get("client_isolation"),
            "location": item.get("location") or item.get("description"),
            "floor": item.get("floor"),
            "online": bool(item.get("online", False)),
            "last_observed": item.get("last_observed"),
        }
        normalized_aps.append(ap_entry)

        if not mac:
            continue
        dev = db.scalar(select(Device).where(Device.mac_address == mac))
        if dev is None:
            continue
        matched_devices += 1

        if not dev.classification_manual:
            apply_classification(
                dev,
                ClassificationResult(
                    category="Access Point",
                    confidence=0.95,
                    source="cudy_controller",
                    device_model=ap_entry["model"],
                ),
            )

        if ap_entry["location"] and not dev.location:
            dev.location = str(ap_entry["location"])[:255]
            enriched_locations += 1
        if ap_entry["floor"] and not dev.floor:
            dev.floor = str(ap_entry["floor"])[:40]
        if ap_entry["name"] and not dev.display_name:
            dev.display_name = str(ap_entry["name"])[:255]

    db.flush()
    status = cudy_store.record_import(normalized_aps, db=db)
    return {
        "imported_aps": len(normalized_aps),
        "matched_devices": matched_devices,
        "enriched_locations": enriched_locations,
        "status": status,
    }
