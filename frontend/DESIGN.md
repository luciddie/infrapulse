# Obsidian design system

Apple-inspired restraint and SprutHub-like device tiles, not a copy of either product. Near-black #09090b, graphite #17171a, surface #262629, text #f5f5f7, muted #a1a1aa, online #8dd47e, offline #f58a8a.

Use system sans-serif, generous spacing, 18-24px card radii, thin borders and subtle atmospheric gradients. Use semantic status text alongside color. Honor reduced motion, keyboard navigation and visible focus.

No fake live statistics, inferred links, or decorative waveforms represented as telemetry. Inventory canvas is illustrative, not physical topology. Show loading, empty and disconnected states. Keep API keys only in memory. Scans require explicit operator authorization and run on the server. Never automatically scan on page load.

Current sections: Overview, Devices, Discovery, Monitoring, Incidents, History and Settings. Verify each against the actual API contract.

## Workspace navigation and inventory

- Keep the sidebar brand, section search, and connection/account footer visible while the route list scrolls. A compact desktop rail retains accessible route names. The mobile navigation is a full-screen drawer with labeled controls and a return-focus target.
- Keep the inventory filter panel separate from transfer actions. Collapse the filters on narrow screens while leaving the card/table switch available. Export uses the same search and facet filters as the inventory.
- Device selection and inspection use separate keyboard-accessible controls. Cards show the reported device type and textual status alongside the icon/color, and selected cards or rows have a visible selection treatment.

## Operational and administrative workspaces

- Place actionable monitoring, incidents and agent inventory above configuration forms. Group controls by task, label active filters and preserve a visible focus treatment.
- Use measured chart values, units and time ranges. Show missing measurements separately from measured zero, and distinguish logical map links from confirmed evidence.
- Keep report previews aligned with the current filter and date range. Show collection, audit and session loading/error states explicitly.
- Use responsive grids and independently scrollable data tables. Long technical values and CSV column descriptions must wrap within panels.

## Design tokens and layout primitives (v2.2.0-rc.8)

- **CSS tokens (`:root` in `frontend/src/style.css`)**: `--bg-canvas: #09090b`, `--bg-surface: #141417`, `--bg-elevated: #1c1c20`, `--border-subtle: #ffffff12`, `--text-primary: #f5f5f7`, `--text-muted: #a1a1aa`, `--accent-online: #8dd47e`, `--accent-offline: #f58a8a`, `--accent-warn: #f5c97e`, `--radius-card: 20px`, `--radius-ctrl: 11px`, `--space-xs: 8px`, `--space-sm: 12px`, `--space-md: 16px`, `--space-lg: 20px`, `--space-xl: 24px`, `--control-h: 40px`.
- **Contrast & legibility**: secondary chart/meta markers use `#9ca3af` and disabled interactive controls keep `opacity: .56`.
- **Workspace composition**: `.workspace-stack` enforces uniform `20px` vertical spacing without touching panels; `.hero` uses compact `22px 0 16px` padding; `.discovery-grid` places `Network discovery` (`1.35fr`) beside `Network profiles` (`0.85fr`) on desktop and collapses to `1fr` below `1000px`; `.hotel-import-panel` spans full container width.
- **Controls & tabs**: `.panel-head .actions` wraps cleanly with `flex: 0 0 auto` horizontal buttons (no clipped header actions); `.operator-tabs` provides a unified pill-tab switcher for `Monitoring` and `Topology`; `.diagnostic-device-bar` aligns device selection in a single horizontal bar; `.operator-kpi` tiles align left consistently with `.integration-kpi` and `.admin-kpi`; `.overview-grid .conn-map-filters` uses `auto-fit` so `Group subnets` stays compact.

For release-candidate visual checks, exercise all 27 navigation destinations at desktop (1920×1080, 1440×900, 1280×720), tablet (768×1024) and mobile (390×844, 360×800) sizes, plus browser zoom levels (80%, 100%, 125%, 150%, 200%), using fictional inventory and explicit unavailable API responses. Keep actual hardware collection verification separate.
