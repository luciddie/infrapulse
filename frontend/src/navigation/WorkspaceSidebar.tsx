import { useEffect, useRef, useState } from 'react';
import {
  Activity, Building2, ChevronDown, ChevronRight, CircleAlert, Clock, Database,
  LayoutDashboard, Laptop, LogOut, Network, PanelLeftClose, PanelLeftOpen,
  Radar, Search, Server, Settings, Shield, User, X,
} from 'lucide-react';
import type { AuthUser } from '../auth/api';

const navigationGroups = [
  { title: 'Core', items: [{ label: 'Overview', Icon: LayoutDashboard }, { label: 'Sites', Icon: Building2 }, { label: 'Operations', Icon: Activity }, { label: 'Topology', Icon: Network }, { label: 'Devices', Icon: Server }, { label: 'Assets', Icon: Server }] },
  { title: 'Discovery & Agents', items: [{ label: 'Discovery', Icon: Radar }, { label: 'Network Agents', Icon: Laptop }, { label: 'Integrations', Icon: Network }] },
  { title: 'Monitoring & Health', items: [{ label: 'Monitoring', Icon: Activity }, { label: 'Diagnostics', Icon: Radar }, { label: 'Incidents', Icon: CircleAlert }, { label: 'Port Incidents', Icon: Shield }, { label: 'Conflicts', Icon: CircleAlert }, { label: 'Events', Icon: Activity }] },
  { title: 'Network & Config', items: [{ label: 'VLAN Intelligence', Icon: Network }, { label: 'Configuration Backups', Icon: Server }, { label: 'Configuration Changes', Icon: Clock }, { label: 'Maintenance', Icon: Clock }, { label: 'Storage Management', Icon: Database }, { label: 'History', Icon: Clock }] },
  { title: 'Fleet & Site', items: [{ label: 'Switches', Icon: Network }, { label: 'Access Points', Icon: Radar }, { label: 'IP Phones', Icon: Server }, { label: 'Televisions', Icon: Laptop }, { label: 'Hotel Rooms', Icon: Server }, { label: 'Reports', Icon: Database }, { label: 'Settings', Icon: Settings }] },
] as const;

export type WorkspacePage = (typeof navigationGroups)[number]['items'][number]['label'];
export const workspacePages: WorkspacePage[] = navigationGroups.flatMap(group => group.items.map(item => item.label));

type Props = {
  page: WorkspacePage;
  compact: boolean;
  mobileOpen: boolean;
  user: AuthUser | null;
  connected: boolean;
  loading: boolean;
  siteName: string;
  onNavigate: (page: WorkspacePage) => void;
  onToggleCompact: () => void;
  onCloseMobile: () => void;
  onLogout: () => void;
};

export function WorkspaceSidebar({ page, compact, mobileOpen, user, connected, loading, siteName, onNavigate, onToggleCompact, onCloseMobile, onLogout }: Props) {
  const [filter, setFilter] = useState('');
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const navigationRef = useRef<HTMLElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const iconOnly = compact && !mobileOpen;
  const search = filter.trim().toLowerCase();
  const filteredGroups = navigationGroups.map(group => ({
    ...group,
    items: group.items.filter(item => group.title.toLowerCase().includes(search) || item.label.toLowerCase().includes(search)),
  })).filter(group => group.items.length > 0);

  useEffect(() => {
    if (mobileOpen) closeRef.current?.focus();
  }, [mobileOpen]);

  useEffect(() => {
    const activeGroup = navigationGroups.find(group => group.items.some(item => item.label === page));
    if (activeGroup) setCollapsed(current => current[activeGroup.title] ? { ...current, [activeGroup.title]: false } : current);
  }, [page]);

  useEffect(() => {
    if (search) return;
    const navigation = navigationRef.current;
    const active = navigation?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!navigation || !active) return;
    const navBounds = navigation.getBoundingClientRect();
    const activeBounds = active.getBoundingClientRect();
    if (activeBounds.top < navBounds.top) navigation.scrollTop -= navBounds.top - activeBounds.top + 6;
    if (activeBounds.bottom > navBounds.bottom) navigation.scrollTop += activeBounds.bottom - navBounds.bottom + 6;
  }, [page, mobileOpen, compact, search, collapsed]);

  const selectPage = (next: WorkspacePage) => {
    setFilter('');
    const group = navigationGroups.find(candidate => candidate.items.some(item => item.label === next));
    if (group) setCollapsed(current => ({ ...current, [group.title]: false }));
    onNavigate(next);
  };

  return (
    <aside
      className={`workspace-sidebar${mobileOpen ? ' open' : ''}`}
      aria-label="Workspace navigation"
      role={mobileOpen ? 'dialog' : undefined}
      aria-modal={mobileOpen || undefined}
      onKeyDown={event => {
        if (event.key === 'Escape' && mobileOpen) {
          setFilter('');
          onCloseMobile();
        }
      }}
    >
      <div className="brand">
        <div className="mark"><Activity size={25} aria-hidden="true" /></div>
        <div className="brand-text"><strong>InfraPulse</strong><small>Infrastructure Intelligence</small></div>
        <button type="button" className="icon-btn sidebar-compact-btn" aria-label={compact ? 'Expand sidebar' : 'Compact sidebar'} title={compact ? 'Expand sidebar' : 'Compact sidebar'} onClick={() => { setFilter(''); onToggleCompact(); }}>
          {compact ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
        </button>
        {mobileOpen && <button ref={closeRef} type="button" className="icon-btn mobile-nav-close" aria-label="Close navigation" onClick={() => { setFilter(''); onCloseMobile(); }}><X size={18} /></button>}
      </div>
      {!iconOnly && (
        <label className="navigation-search">
          <Search size={16} aria-hidden="true" />
          <input aria-label="Find a section" placeholder="Find a section…" value={filter} onChange={event => setFilter(event.target.value)} />
          {filter && <button type="button" aria-label="Clear section search" onClick={() => setFilter('')}><X size={14} /></button>}
        </label>
      )}
      <nav ref={navigationRef} aria-label="Main navigation">
        {filteredGroups.map((group, index) => {
          const containsActive = group.items.some(item => item.label === page);
          const isCollapsed = Boolean(collapsed[group.title]) && !iconOnly && !search;
          const groupId = `nav-section-${index}`;
          return (
            <div className={`nav-group${containsActive ? ' contains-active' : ''}`} key={group.title}>
              {!iconOnly && <button type="button" className="nav-group-label nav-group-toggle" aria-label={`Toggle ${group.title}`} aria-expanded={!isCollapsed} aria-controls={groupId} disabled={Boolean(search)} onClick={() => setCollapsed(current => ({ ...current, [group.title]: !current[group.title] }))}>
                <span>{group.title}</span>{isCollapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
              </button>}
              <div id={groupId} className="nav-group-items" hidden={isCollapsed}>
                {group.items.map(({ label, Icon }) => <button key={label} type="button" className={`nav-entry${page === label ? ' active' : ''}`} aria-label={label} aria-current={page === label ? 'page' : undefined} title={iconOnly ? label : undefined} onClick={() => selectPage(label)}><Icon size={18} aria-hidden="true" /><span>{label}</span></button>)}
              </div>
            </div>
          );
        })}
        {filteredGroups.length === 0 && <p className="navigation-empty" role="status">No matching sections.</p>}
      </nav>
      <div className="sidebar-footer">
        {user && <div className="side-user"><div className="side-user-meta"><User size={18} /><div><strong>{user.display_name}</strong><small>@{user.username} · {user.role}</small></div></div><button type="button" className="side-logout" aria-label="Log out" title="Log out" onClick={onLogout}><LogOut size={16} /></button></div>}
        <div className="side-status" title={`${connected ? 'API connected' : loading ? 'Connecting...' : 'Not connected'} · ${siteName}`}><i className={connected ? 'dot good' : 'dot'} /><div><strong>{connected ? 'API connected' : loading ? 'Connecting...' : 'Not connected'}</strong><small>{siteName}</small></div></div>
      </div>
    </aside>
  );
}
