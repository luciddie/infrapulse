export type LinkStatus = 'corroborated' | 'one_sided' | 'unresolved' | 'stale';

export interface TopologyNode {
  id: number;
  device_uid: string;
  ip_address: string;
  hostname: string | null;
  display_name: string | null;
  status: string;
}

export interface TopologyLink {
  id: string;
  source_device_id: number;
  source_interface_id: number;
  source_interface: string;
  target_device_id: number | null;
  target_interface_id: number | null;
  target_interface: string | null;
  remote_chassis_id: string;
  remote_port_id: string;
  protocol: string;
  status: LinkStatus;
  evidence_ids: number[];
  expires_at: string;
}

export interface TopologyPageData {
  total: number;
  limit: number;
  offset: number;
  observed_at: string;
  nodes: TopologyNode[];
  links: TopologyLink[];
}

export interface InterfaceRow {
  id: number;
  device_id: number;
  collector: string;
  interface_key: string;
  name: string;
  description: string | null;
  mac_address: string | null;
  admin_status: string;
  oper_status: string;
  speed_bps: number | null;
  first_seen: string;
  last_seen: string;
}

export interface InterfacePage {
  total: number;
  limit: number;
  offset: number;
  interfaces: InterfaceRow[];
}
