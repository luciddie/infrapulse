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

For release-candidate visual checks, exercise all navigation destinations at desktop (1920×1080, 1440×900, 1280×720), tablet (768×1024) and mobile (390×844, 360×800) sizes using fictional inventory and explicit unavailable API responses. Keep actual hardware collection verification separate.
