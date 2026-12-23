"""Availability, SLA, MTTR, MTBF, latency, and packet-loss analytics service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import threading
import time
from uuid import UUID

from sqlalchemy import case, func, or_, select, text
from sqlalchemy.orm import Session

from app.models.asset import DeviceGroup, DeviceGroupMember
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.incident import Incident
from app.models.maintenance import MaintenanceTarget, MaintenanceWindow

WINDOW_PRESETS: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}

DEFAULT_BUCKET_MINUTES: dict[str, int] = {
    "24h": 60,
    "7d": 360,
    "30d": 1440,
    "90d": 1440,
}

STALE_THRESHOLD_SECONDS = 900  # 15 minutes

_SLA_CACHE_LOCK = threading.Lock()
_SLA_CACHE: dict[tuple, tuple[float, dict]] = {}
_SLA_INFLIGHT: dict[tuple, threading.Lock] = {}
_SLA_CACHE_TTL_SEC = 3.0


def invalidate_sla_cache() -> None:
    with _SLA_CACHE_LOCK:
        _SLA_CACHE.clear()


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_window_bounds(
    window: str,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    now: datetime | None = None,
) -> tuple[datetime, datetime, str]:
    """Resolve [window_start, window_end] in UTC for preset or custom range."""
    current = _ensure_utc(now or datetime.now(timezone.utc))
    if window == "custom":
        if start_at is None or end_at is None:
            raise ValueError("start_at and end_at are required when window='custom'")
        w_start = _ensure_utc(start_at)
        w_end = _ensure_utc(end_at)
        if w_end <= w_start:
            raise ValueError("end_at must be strictly after start_at")
        if (w_end - w_start) > timedelta(days=366):
            raise ValueError("Custom window cannot exceed 366 days")
        return w_start, w_end, "custom"
    delta = WINDOW_PRESETS.get(window)
    if delta is None:
        raise ValueError(f"Unsupported window '{window}'; expected 24h, 7d, 30d, or custom")
    return current - delta, current, window


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda pair: pair[0])
    merged: list[tuple[datetime, datetime]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _overlap_seconds(
    a_intervals: list[tuple[datetime, datetime]],
    b_intervals: list[tuple[datetime, datetime]],
) -> float:
    """Total overlap duration in seconds between two merged interval lists."""
    total = 0.0
    i = 0
    j = 0
    while i < len(a_intervals) and j < len(b_intervals):
        a_start, a_end = a_intervals[i]
        b_start, b_end = b_intervals[j]
        start = max(a_start, b_start)
        end = min(a_end, b_end)
        if end > start:
            total += (end - start).total_seconds()
        if a_end <= b_end:
            i += 1
        else:
            j += 1
    return total


def compute_sla_analytics(
    db: Session,
    *,
    window: str = "24h",
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    sla_target_pct: float = 99.9,
    group_id: int | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    now: datetime | None = None,
) -> dict:
    """Compute availability, uptime/downtime, MTTR/MTBF, latency, and packet loss via batched SQL."""
    use_cache = (
        start_at is None
        and end_at is None
        and now is None
        and not os.environ.get("PYTEST_CURRENT_TEST")
    )
    cache_key = (
        window,
        sla_target_pct,
        group_id,
        site_id,
        tuple(sorted(allowed_site_ids)) if allowed_site_ids is not None else None,
        (q or "").strip().lower(),
        limit,
        offset,
    )
    inflight_lock: threading.Lock | None = None
    if use_cache:
        now_mono = time.monotonic()
        with _SLA_CACHE_LOCK:
            hit = _SLA_CACHE.get(cache_key)
            if hit is not None and (now_mono - hit[0]) < _SLA_CACHE_TTL_SEC:
                return hit[1]
            if len(_SLA_INFLIGHT) >= 256:
                stale_keys = [k for k, lk in _SLA_INFLIGHT.items() if not lk.locked() and k != cache_key]
                for k in stale_keys[:128]:
                    _SLA_INFLIGHT.pop(k, None)
            inflight_lock = _SLA_INFLIGHT.setdefault(cache_key, threading.Lock())
        inflight_lock.acquire()
        try:
            now_mono = time.monotonic()
            with _SLA_CACHE_LOCK:
                hit = _SLA_CACHE.get(cache_key)
                if hit is not None and (now_mono - hit[0]) < _SLA_CACHE_TTL_SEC:
                    return hit[1]
            return _compute_sla_analytics_uncached(
                db,
                window=window,
                start_at=start_at,
                end_at=end_at,
                sla_target_pct=sla_target_pct,
                group_id=group_id,
                site_id=site_id,
                allowed_site_ids=allowed_site_ids,
                q=q,
                limit=limit,
                offset=offset,
                now=now,
                cache_key=cache_key,
            )
        finally:
            inflight_lock.release()
    return _compute_sla_analytics_uncached(
        db,
        window=window,
        start_at=start_at,
        end_at=end_at,
        sla_target_pct=sla_target_pct,
        group_id=group_id,
        site_id=site_id,
        allowed_site_ids=allowed_site_ids,
        q=q,
        limit=limit,
        offset=offset,
        now=now,
        cache_key=None,
    )


def _compute_sla_analytics_uncached(
    db: Session,
    *,
    window: str = "24h",
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    sla_target_pct: float = 99.9,
    group_id: int | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    now: datetime | None = None,
    cache_key: tuple | None = None,
) -> dict:
    current = _ensure_utc(now or datetime.now(timezone.utc))
    w_start, w_end, resolved_window = resolve_window_bounds(
        window, start_at=start_at, end_at=end_at, now=current
    )
    window_seconds = max(1.0, (w_end - w_start).total_seconds())

    device_stmt = select(Device)
    if site_id is not None:
        device_stmt = device_stmt.where(Device.site_id == site_id)
    if allowed_site_ids is not None:
        if not allowed_site_ids:
            device_stmt = device_stmt.where(Device.id == -1)
        else:
            device_stmt = device_stmt.where(Device.site_id.in_(allowed_site_ids))
    if group_id is not None:
        device_stmt = device_stmt.join(
            DeviceGroupMember, DeviceGroupMember.device_id == Device.id
        ).where(DeviceGroupMember.group_id == group_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        device_stmt = device_stmt.where(
            or_(
                Device.ip_address.ilike(pattern),
                Device.hostname.ilike(pattern),
                Device.display_name.ilike(pattern),
                Device.vendor.ilike(pattern),
                Device.category.ilike(pattern),
            )
        )

    total_devices = int(
        db.scalar(select(func.count()).select_from(device_stmt.subquery())) or 0
    )
    devices = list(
        db.scalars(device_stmt.order_by(Device.id.asc()).offset(offset).limit(limit))
    )
    device_ids = [d.id for d in devices]
    device_uids = [d.device_uid for d in devices if d.device_uid is not None]

    # 1. Batched HealthCheck SQL aggregation per device
    checks_by_device: dict[int, dict] = {}
    if device_ids:
        hc_rows = db.execute(
            select(
                HealthCheck.device_id.label("device_id"),
                func.count(HealthCheck.id).label("total_checks"),
                func.sum(
                    case((HealthCheck.status == "online", 1), else_=0)
                ).label("online_checks"),
                func.avg(HealthCheck.latency_ms).label("avg_latency_ms"),
                func.min(HealthCheck.latency_ms).label("min_latency_ms"),
                func.max(HealthCheck.latency_ms).label("max_latency_ms"),
                func.max(HealthCheck.checked_at).label("latest_checked_at"),
            )
            .where(
                HealthCheck.device_id.in_(device_ids),
                HealthCheck.checked_at >= w_start,
                HealthCheck.checked_at <= w_end,
            )
            .group_by(HealthCheck.device_id)
        ).all()
        for row in hc_rows:
            checks_by_device[int(row.device_id)] = {
                "total_checks": int(row.total_checks or 0),
                "online_checks": int(row.online_checks or 0),
                "avg_latency_ms": float(row.avg_latency_ms) if row.avg_latency_ms is not None else None,
                "min_latency_ms": float(row.min_latency_ms) if row.min_latency_ms is not None else None,
                "max_latency_ms": float(row.max_latency_ms) if row.max_latency_ms is not None else None,
                "latest_checked_at": _ensure_utc(row.latest_checked_at) if row.latest_checked_at else None,
            }

    # 2. Batched Incident retrieval overlapping [w_start, w_end]
    incidents_by_device: dict[int, list[Incident]] = {}
    if device_ids:
        inc_rows = db.scalars(
            select(Incident).where(
                Incident.device_id.in_(device_ids),
                Incident.started_at < w_end,
                or_(Incident.resolved_at.is_(None), Incident.resolved_at > w_start),
            )
        )
        for inc in inc_rows:
            incidents_by_device.setdefault(inc.device_id, []).append(inc)

    # 3. Batched MaintenanceWindow retrieval overlapping [w_start, w_end]
    maint_by_uid: dict[UUID, list[tuple[datetime, datetime]]] = {}
    if device_uids:
        mw_rows = db.execute(
            select(
                MaintenanceTarget.device_uid,
                MaintenanceWindow.starts_at,
                MaintenanceWindow.ends_at,
            )
            .join(
                MaintenanceWindow,
                MaintenanceWindow.window_uid == MaintenanceTarget.window_uid,
            )
            .where(
                MaintenanceTarget.device_uid.in_(device_uids),
                MaintenanceWindow.cancelled_at.is_(None),
                MaintenanceWindow.starts_at < w_end,
                MaintenanceWindow.ends_at > w_start,
            )
        ).all()
        for uid, m_start, m_end in mw_rows:
            s_utc = max(w_start, _ensure_utc(m_start))
            e_utc = min(w_end, _ensure_utc(m_end))
            if e_utc > s_utc:
                maint_by_uid.setdefault(uid, []).append((s_utc, e_utc))

    # 4. Group memberships for returned devices
    groups_by_device: dict[int, list[dict]] = {}
    if device_ids:
        grp_rows = db.execute(
            select(
                DeviceGroupMember.device_id,
                DeviceGroup.id,
                DeviceGroup.name,
            )
            .join(DeviceGroup, DeviceGroup.id == DeviceGroupMember.group_id)
            .where(DeviceGroupMember.device_id.in_(device_ids))
        ).all()
        for dev_id, g_id, g_name in grp_rows:
            groups_by_device.setdefault(int(dev_id), []).append({"id": int(g_id), "name": g_name})

    is_live_window = abs((current - w_end).total_seconds()) <= 300
    items: list[dict] = []
    group_acc: dict[int, dict] = {}
    uptimes: list[float] = []
    mttrs: list[float] = []
    mtbfs: list[float] = []
    sla_met_count = 0
    sla_breached_count = 0
    insufficient_data_count = 0
    stale_count = 0

    for dev in devices:
        hc = checks_by_device.get(dev.id)
        total_checks = hc["total_checks"] if hc else 0
        online_checks = hc["online_checks"] if hc else 0
        latest_checked_at = hc["latest_checked_at"] if hc else None

        inc_list = incidents_by_device.get(dev.id, [])
        raw_intervals: list[tuple[datetime, datetime]] = []
        resolved_durations: list[float] = []
        for inc in inc_list:
            i_start = max(w_start, _ensure_utc(inc.started_at))
            i_end = min(w_end, _ensure_utc(inc.resolved_at) if inc.resolved_at else w_end)
            if i_end > i_start:
                raw_intervals.append((i_start, i_end))
            if inc.resolved_at is not None:
                res_dur = (_ensure_utc(inc.resolved_at) - _ensure_utc(inc.started_at)).total_seconds()
                if res_dur >= 0:
                    resolved_durations.append(res_dur)

        merged_incidents = _merge_intervals(raw_intervals)
        raw_downtime_seconds = sum((e - s).total_seconds() for s, e in merged_incidents)
        merged_maint = _merge_intervals(maint_by_uid.get(dev.device_uid, [])) if dev.device_uid else []
        maintenance_excluded_seconds = _overlap_seconds(merged_incidents, merged_maint)
        effective_downtime_seconds = max(0.0, raw_downtime_seconds - maintenance_excluded_seconds)

        # Effective denominator excludes planned maintenance window seconds so scheduled work doesn't penalize SLA
        total_maint_seconds = sum((e - s).total_seconds() for s, e in merged_maint)
        sla_denominator = max(1.0, window_seconds - total_maint_seconds)

        if total_checks == 0 and len(inc_list) == 0:
            data_quality = "insufficient_data"
            uptime_pct = None
            sla_met = None
            insufficient_data_count += 1
        else:
            if total_checks == 0:
                data_quality = "insufficient_data"
                insufficient_data_count += 1
            elif (
                (is_live_window and latest_checked_at is not None and (current - latest_checked_at).total_seconds() > STALE_THRESHOLD_SECONDS)
                or total_checks < 2
            ):
                data_quality = "stale"
                stale_count += 1
            else:
                data_quality = "ok"

            if total_checks > 0 and len(inc_list) == 0:
                # Use probe success ratio bounded against maintenance
                uptime_pct = round((online_checks / total_checks) * 100.0, 4)
            else:
                uptime_pct = round(
                    max(0.0, min(100.0, (1.0 - (effective_downtime_seconds / sla_denominator)) * 100.0)),
                    4,
                )
            sla_met = uptime_pct >= sla_target_pct
            if sla_met:
                sla_met_count += 1
            else:
                sla_breached_count += 1
            uptimes.append(uptime_pct)

        mttr_seconds = (
            round(sum(resolved_durations) / len(resolved_durations), 2)
            if resolved_durations
            else None
        )
        if mttr_seconds is not None:
            mttrs.append(mttr_seconds)

        incident_count = len(inc_list)
        mtbf_seconds = (
            round(max(0.0, window_seconds - raw_downtime_seconds) / incident_count, 2)
            if incident_count > 0
            else None
        )
        if mtbf_seconds is not None:
            mtbfs.append(mtbf_seconds)

        packet_loss_pct = (
            round(((total_checks - online_checks) / total_checks) * 100.0, 2)
            if total_checks > 0
            else None
        )

        dev_groups = groups_by_device.get(dev.id, [])
        item = {
            "device_id": dev.id,
            "device_uid": str(dev.device_uid) if dev.device_uid else None,
            "ip_address": dev.ip_address,
            "hostname": dev.hostname,
            "display_name": dev.display_name,
            "category": dev.category,
            "status": dev.status,
            "groups": dev_groups,
            "uptime_pct": uptime_pct,
            "sla_met": sla_met,
            "raw_downtime_seconds": round(raw_downtime_seconds, 2),
            "maintenance_excluded_seconds": round(maintenance_excluded_seconds, 2),
            "effective_downtime_seconds": round(effective_downtime_seconds, 2),
            "incident_count": incident_count,
            "mttr_seconds": mttr_seconds,
            "mtbf_seconds": mtbf_seconds,
            "total_checks": total_checks,
            "online_checks": online_checks,
            "packet_loss_pct": packet_loss_pct,
            "avg_latency_ms": round(hc["avg_latency_ms"], 2) if hc and hc["avg_latency_ms"] is not None else None,
            "min_latency_ms": round(hc["min_latency_ms"], 2) if hc and hc["min_latency_ms"] is not None else None,
            "max_latency_ms": round(hc["max_latency_ms"], 2) if hc and hc["max_latency_ms"] is not None else None,
            "latest_checked_at": latest_checked_at.isoformat() if latest_checked_at else None,
            "data_quality": data_quality,
        }
        items.append(item)

        for grp in dev_groups:
            acc = group_acc.setdefault(
                grp["id"],
                {
                    "group_id": grp["id"],
                    "group_name": grp["name"],
                    "device_count": 0,
                    "uptimes": [],
                    "downtime_seconds": 0.0,
                    "sla_breached_count": 0,
                    "insufficient_data_count": 0,
                },
            )
            acc["device_count"] += 1
            acc["downtime_seconds"] += effective_downtime_seconds
            if uptime_pct is not None:
                acc["uptimes"].append(uptime_pct)
                if not sla_met:
                    acc["sla_breached_count"] += 1
            else:
                acc["insufficient_data_count"] += 1

    groups_summary = [
        {
            "group_id": g["group_id"],
            "group_name": g["group_name"],
            "device_count": g["device_count"],
            "avg_uptime_pct": round(sum(g["uptimes"]) / len(g["uptimes"]), 4) if g["uptimes"] else None,
            "effective_downtime_seconds": round(g["downtime_seconds"], 2),
            "sla_breached_count": g["sla_breached_count"],
            "insufficient_data_count": g["insufficient_data_count"],
        }
        for g in sorted(group_acc.values(), key=lambda x: x["group_name"].lower())
    ]

    result = {
        "window": resolved_window,
        "start_at": w_start.isoformat(),
        "end_at": w_end.isoformat(),
        "sla_target_pct": sla_target_pct,
        "total": total_devices,
        "limit": limit,
        "offset": offset,
        "summary": {
            "total_devices": total_devices,
            "evaluated_devices": len(items),
            "avg_uptime_pct": round(sum(uptimes) / len(uptimes), 4) if uptimes else None,
            "sla_met_count": sla_met_count,
            "sla_breached_count": sla_breached_count,
            "insufficient_data_count": insufficient_data_count,
            "stale_count": stale_count,
            "avg_mttr_seconds": round(sum(mttrs) / len(mttrs), 2) if mttrs else None,
            "avg_mtbf_seconds": round(sum(mtbfs) / len(mtbfs), 2) if mtbfs else None,
        },
        "groups": groups_summary,
        "devices": items,
    }
    if cache_key is not None:
        with _SLA_CACHE_LOCK:
            if len(_SLA_CACHE) >= 128:
                oldest_key = min(_SLA_CACHE, key=lambda k: _SLA_CACHE[k][0])
                _SLA_CACHE.pop(oldest_key, None)
            _SLA_CACHE[cache_key] = (time.monotonic(), result)
    return result


def compute_device_timeseries(
    db: Session,
    *,
    device_id: int,
    window: str = "24h",
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    bucket_minutes: int | None = None,
    now: datetime | None = None,
) -> dict | None:
    """Return time-bucketed latency and packet-loss points for a device."""
    device = db.get(Device, device_id)
    if device is None:
        return None

    current = _ensure_utc(now or datetime.now(timezone.utc))
    w_start, w_end, resolved_window = resolve_window_bounds(
        window, start_at=start_at, end_at=end_at, now=current
    )
    if bucket_minutes is None:
        if resolved_window in DEFAULT_BUCKET_MINUTES:
            bucket_minutes = DEFAULT_BUCKET_MINUTES[resolved_window]
        else:
            span_hours = (w_end - w_start).total_seconds() / 3600.0
            bucket_minutes = 60 if span_hours <= 48 else (360 if span_hours <= 240 else 1440)
    bucket_seconds = max(60, bucket_minutes * 60)
    start_epoch = int(w_start.timestamp())
    points = []
    total_samples = 0

    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
    if is_pg:
        agg_rows = db.execute(
            text(
                """
                SELECT
                    GREATEST(0, floor((extract(epoch FROM checked_at) - :start_epoch) / :bucket_seconds))::bigint AS b_idx,
                    count(id) AS total_samples,
                    sum(CASE WHEN status = 'online' THEN 1 ELSE 0 END) AS online_count,
                    avg(latency_ms) AS avg_lat,
                    min(latency_ms) AS min_lat,
                    max(latency_ms) AS max_lat
                FROM health_checks
                WHERE device_id = :device_id
                  AND checked_at >= :w_start
                  AND checked_at <= :w_end
                GROUP BY b_idx
                ORDER BY b_idx ASC
                """
            ),
            {
                "device_id": device_id,
                "w_start": w_start,
                "w_end": w_end,
                "start_epoch": start_epoch,
                "bucket_seconds": bucket_seconds,
            },
        ).mappings()
        for r in agg_rows:
            idx = int(r["b_idx"])
            total = int(r["total_samples"] or 0)
            online = int(r["online_count"] or 0)
            total_samples += total
            b_start = w_start + timedelta(seconds=idx * bucket_seconds)
            points.append(
                {
                    "bucket_start": b_start.isoformat(),
                    "sample_count": total,
                    "online_count": online,
                    "packet_loss_pct": round(((total - online) / total) * 100.0, 2) if total else None,
                    "avg_latency_ms": round(float(r["avg_lat"]), 2) if r["avg_lat"] is not None else None,
                    "min_latency_ms": round(float(r["min_lat"]), 2) if r["min_lat"] is not None else None,
                    "max_latency_ms": round(float(r["max_lat"]), 2) if r["max_lat"] is not None else None,
                }
            )
    else:
        rows = db.execute(
            select(
                HealthCheck.checked_at,
                HealthCheck.status,
                HealthCheck.latency_ms,
            )
            .where(
                HealthCheck.device_id == device_id,
                HealthCheck.checked_at >= w_start,
                HealthCheck.checked_at <= w_end,
            )
            .order_by(HealthCheck.checked_at.asc())
        ).all()
        total_samples = len(rows)

        buckets: dict[int, dict] = {}
        for checked_at, status, latency_ms in rows:
            ts = int(_ensure_utc(checked_at).timestamp())
            idx = max(0, (ts - start_epoch) // bucket_seconds)
            b = buckets.setdefault(
                idx,
                {"total": 0, "online": 0, "latencies": []},
            )
            b["total"] += 1
            if status == "online":
                b["online"] += 1
            if latency_ms is not None:
                b["latencies"].append(float(latency_ms))

        for idx in sorted(buckets.keys()):
            b = buckets[idx]
            b_start = w_start + timedelta(seconds=idx * bucket_seconds)
            lats = b["latencies"]
            total = b["total"]
            online = b["online"]
            points.append(
                {
                    "bucket_start": b_start.isoformat(),
                    "sample_count": total,
                    "online_count": online,
                    "packet_loss_pct": round(((total - online) / total) * 100.0, 2) if total else None,
                    "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
                    "min_latency_ms": round(min(lats), 2) if lats else None,
                    "max_latency_ms": round(max(lats), 2) if lats else None,
                }
            )

    return {
        "device_id": device.id,
        "ip_address": device.ip_address,
        "hostname": device.hostname,
        "window": resolved_window,
        "start_at": w_start.isoformat(),
        "end_at": w_end.isoformat(),
        "bucket_minutes": bucket_minutes,
        "total_samples": total_samples,
        "points": points,
    }
