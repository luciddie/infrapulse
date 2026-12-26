"""Reports Center generation, CSV/PDF rendering, and schedule helpers."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.asset import DeviceGroupMember
from app.models.device import Device
from app.models.device_audit import DeviceAudit
from app.models.device_event import DeviceEvent
from app.models.incident import Incident
from app.models.report_schedule import ReportRun, ReportSchedule
from app.services.sla_analytics import compute_sla_analytics, resolve_window_bounds

CADENCE_DELTAS: dict[str, timedelta] = {
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "monthly": timedelta(days=30),
}


def compute_next_run(cadence: str, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current + CADENCE_DELTAS.get(cadence, timedelta(days=7))


def _apply_device_site_scope(stmt, site_id: int | None, allowed_site_ids: set[int] | None):
    if site_id is not None:
        stmt = stmt.where(Device.site_id == site_id)
    if allowed_site_ids is not None:
        stmt = stmt.where(Device.site_id.in_(allowed_site_ids))
    return stmt


def generate_scheduled_report(db: Session, schedule: ReportSchedule, now: datetime) -> ReportRun:
    report = build_report(
        db,
        report_type=schedule.report_type,
        window=schedule.window,
        sla_target_pct=schedule.sla_target_pct,
        group_id=schedule.group_id,
        site_id=schedule.site_id,
        limit=5000,
    )
    artifact = render_report_pdf(report) if schedule.export_format == "pdf" else render_report_csv(report)
    schedule.last_run_at = now
    schedule.last_row_count = len(report["rows"])
    schedule.next_run_at = compute_next_run(schedule.cadence, now) if schedule.enabled else None
    run = ReportRun(
        schedule_id=schedule.id,
        report_type=schedule.report_type,
        export_format=schedule.export_format,
        status="completed",
        row_count=schedule.last_row_count,
        generated_at=now,
        artifact=artifact,
    )
    db.add(run)
    return run


def build_report(
    db: Session,
    *,
    report_type: str,
    window: str = "7d",
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    sla_target_pct: float = 99.9,
    group_id: int | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    status_filter: str | None = None,
    q: str | None = None,
    limit: int = 200,
) -> dict:
    now = datetime.now(timezone.utc)
    w_start, w_end, resolved_window = resolve_window_bounds(
        window, start_at=start_at, end_at=end_at, now=now
    )

    if report_type == "inventory":
        stmt = _apply_device_site_scope(select(Device), site_id, allowed_site_ids)
        if group_id is not None:
            stmt = stmt.join(
                DeviceGroupMember, DeviceGroupMember.device_id == Device.id
            ).where(DeviceGroupMember.group_id == group_id)
        if status_filter and status_filter != "all":
            stmt = stmt.where(Device.status == status_filter)
        if q and q.strip():
            pat = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    Device.ip_address.ilike(pat),
                    Device.hostname.ilike(pat),
                    Device.vendor.ilike(pat),
                    Device.category.ilike(pat),
                )
            )
        total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        devices = list(db.scalars(stmt.order_by(Device.id.asc()).limit(limit)))
        columns = ["id", "ip_address", "hostname", "display_name", "category", "vendor", "status", "site", "last_seen"]
        rows = [
            {
                "id": d.id,
                "ip_address": d.ip_address,
                "hostname": d.hostname or "",
                "display_name": d.display_name or "",
                "category": d.category or "Unknown",
                "vendor": d.vendor or "Unknown",
                "status": d.status,
                "site": d.site or "",
                "last_seen": d.last_seen.isoformat() if d.last_seen else "",
            }
            for d in devices
        ]
        return {
            "report_type": "inventory",
            "title": "Inventory Report",
            "generated_at": now.isoformat(),
            "window": resolved_window,
            "total": total,
            "summary": {"total_devices": total, "exported_rows": len(rows)},
            "columns": columns,
            "rows": rows,
        }

    if report_type in ("availability", "sla"):
        sla = compute_sla_analytics(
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
            now=now,
        )
        if report_type == "availability":
            columns = [
                "device_id",
                "ip_address",
                "hostname",
                "uptime_pct",
                "effective_downtime_seconds",
                "avg_latency_ms",
                "packet_loss_pct",
                "data_quality",
            ]
            title = "Availability Report"
        else:
            columns = [
                "device_id",
                "ip_address",
                "hostname",
                "uptime_pct",
                "sla_met",
                "mttr_seconds",
                "mtbf_seconds",
                "maintenance_excluded_seconds",
                "data_quality",
            ]
            title = f"SLA Compliance Report (Target {sla_target_pct}%)"
        rows = [{col: item.get(col) for col in columns} for item in sla["devices"]]
        return {
            "report_type": report_type,
            "title": title,
            "generated_at": now.isoformat(),
            "window": resolved_window,
            "total": sla["total"],
            "summary": sla["summary"],
            "columns": columns,
            "rows": rows,
        }

    if report_type == "incidents":
        stmt = _apply_device_site_scope(
            select(Incident, Device)
            .join(Device, Device.id == Incident.device_id)
            .where(
                Incident.started_at >= w_start,
                Incident.started_at <= w_end,
            ),
            site_id,
            allowed_site_ids,
        )
        if status_filter and status_filter != "all":
            stmt = stmt.where(Incident.status == status_filter)
        if group_id is not None:
            stmt = stmt.join(
                DeviceGroupMember, DeviceGroupMember.device_id == Device.id
            ).where(DeviceGroupMember.group_id == group_id)
        if q and q.strip():
            pat = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    Device.ip_address.ilike(pat),
                    Device.hostname.ilike(pat),
                    Incident.reason.ilike(pat),
                )
            )
        items = db.execute(stmt.order_by(Incident.started_at.desc()).limit(limit)).all()
        columns = [
            "incident_id",
            "ip_address",
            "hostname",
            "severity",
            "status",
            "reason",
            "started_at",
            "resolved_at",
            "acknowledged_by",
            "suppressed_by_maintenance",
        ]
        rows = [
            {
                "incident_id": inc.id,
                "ip_address": dev.ip_address,
                "hostname": dev.hostname or "",
                "severity": inc.severity,
                "status": inc.status,
                "reason": inc.reason,
                "started_at": inc.started_at.isoformat() if inc.started_at else "",
                "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else "",
                "acknowledged_by": inc.acknowledged_by or "",
                "suppressed_by_maintenance": inc.suppressed_by_maintenance,
            }
            for inc, dev in items
        ]
        return {
            "report_type": "incidents",
            "title": "Incident History Report",
            "generated_at": now.isoformat(),
            "window": resolved_window,
            "total": len(rows),
            "summary": {
                "total_incidents": len(rows),
                "open": sum(1 for r in rows if r["status"] == "open"),
                "resolved": sum(1 for r in rows if r["status"] == "resolved"),
            },
            "columns": columns,
            "rows": rows,
        }

    if report_type == "changes":
        ev_stmt = _apply_device_site_scope(
            select(DeviceEvent, Device)
            .join(Device, Device.id == DeviceEvent.device_id)
            .where(DeviceEvent.created_at >= w_start, DeviceEvent.created_at <= w_end),
            site_id,
            allowed_site_ids,
        )
        ev_rows = db.execute(ev_stmt.order_by(DeviceEvent.created_at.desc()).limit(limit)).all()
        au_stmt = _apply_device_site_scope(
            select(DeviceAudit, Device)
            .join(Device, Device.id == DeviceAudit.device_id)
            .where(DeviceAudit.created_at >= w_start, DeviceAudit.created_at <= w_end),
            site_id,
            allowed_site_ids,
        )
        au_rows = db.execute(au_stmt.order_by(DeviceAudit.created_at.desc()).limit(limit)).all()
        combined: list[dict] = []
        for ev, dev in ev_rows:
            combined.append(
                {
                    "timestamp": ev.created_at.isoformat() if ev.created_at else "",
                    "kind": ev.event_type,
                    "ip_address": dev.ip_address,
                    "hostname": dev.hostname or "",
                    "source": ev.source,
                    "summary": json.dumps(ev.details)[:120] if ev.details else "",
                }
            )
        for au, dev in au_rows:
            combined.append(
                {
                    "timestamp": au.created_at.isoformat() if au.created_at else "",
                    "kind": f"METADATA_{au.action.upper()}",
                    "ip_address": dev.ip_address,
                    "hostname": dev.hostname or "",
                    "source": "operator",
                    "summary": json.dumps(au.changes)[:120] if au.changes else "",
                }
            )
        combined.sort(key=lambda r: r["timestamp"], reverse=True)
        combined = combined[:limit]
        columns = ["timestamp", "kind", "ip_address", "hostname", "source", "summary"]
        return {
            "report_type": "changes",
            "title": "Infrastructure Changes Report",
            "generated_at": now.isoformat(),
            "window": resolved_window,
            "total": len(combined),
            "summary": {"total_changes": len(combined)},
            "columns": columns,
            "rows": combined,
        }

    raise ValueError(f"Unsupported report_type '{report_type}'")


def _csv_safe_cell(val: object) -> str:
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def render_report_csv(report: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    columns = report["columns"]
    writer.writerow(columns)
    for row in report["rows"]:
        writer.writerow([_csv_safe_cell(row.get(col)) for col in columns])
    return buf.getvalue().encode("utf-8")


def _find_unicode_ttf() -> str | None:
    import os

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("ascii", errors="replace").decode("ascii")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_report_pdf(report: dict) -> bytes:
    """Render PDF with full UTF-8 / Cyrillic support via fpdf2 + TrueType font when available."""
    lines: list[str] = [
        f"InfraPulse — {report['title']}",
        f"Generated: {report['generated_at']} | Window: {report['window']} | Rows: {len(report['rows'])}",
        "-" * 92,
        " | ".join(report["columns"]),
        "-" * 92,
    ]
    for row in report["rows"][:150]:
        vals = [str(row.get(col) if row.get(col) is not None else "-")[:28] for col in report["columns"]]
        lines.append(" | ".join(vals))

    ttf_path = _find_unicode_ttf()
    if ttf_path:
        try:
            from fpdf import FPDF

            pdf = FPDF(orientation="L", unit="mm", format="A4")
            pdf.set_auto_page_break(auto=True, margin=12)
            pdf.add_page()
            pdf.add_font("DejaVu", "", ttf_path)
            pdf.set_font("DejaVu", size=12)
            pdf.cell(0, 8, lines[0], new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("DejaVu", size=8)
            for line in lines[1:]:
                pdf.multi_cell(0, 4.5, line)
            return bytes(pdf.output())
        except Exception:
            pass

    # Fallback ASCII PDF 1.4 renderer
    pages_lines = [lines[i : i + 42] for i in range(0, max(1, len(lines)), 42)]
    objects: list[bytes] = []
    page_obj_ids: list[int] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"")  # placeholder for Pages
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n")

    next_id = 4
    for p_lines in pages_lines:
        stream_parts = ["BT", "/F1 9 Tf", "40 760 Td", "14 TL"]
        for line in p_lines:
            stream_parts.append(f"({_pdf_escape(line[:110])}) Tj T*")
        stream_parts.append("ET")
        stream_bytes = "\n".join(stream_parts).encode("ascii")
        content_id = next_id
        page_id = next_id + 1
        next_id += 2
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode("ascii")
        )
        page_obj_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("ascii")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)
