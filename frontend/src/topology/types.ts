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

export interface PortEvent {
  interface_id: number;
  observed_at: string;
  previous_status: string;
  current_status: string;
  event_type: 'link_up' | 'link_down';
}
export interface TrafficRates {
  interval_seconds: number | null;
  quality: string;
  rx_bps: number | null;
  tx_bps: number | null;
  rx_utilization_percent: number | null;
  tx_utilization_percent: number | null;
  rx_errors_per_second: number | null;
  tx_errors_per_second: number | null;
  rx_discards_per_second: number | null;
  tx_discards_per_second: number | null;
}
export interface PortSample {
  id: number;
  collected_at: string;
  admin_status: string;
  oper_status: string;
  rx_bytes: string | null;
  tx_bytes: string | null;
  rates: TrafficRates;
  event: PortEvent | null;
}
export interface PortHistory {
  total: number;
  limit: number;
  offset: number;
  samples: PortSample[];
}
export interface PortEvents {
  observed_at: string;
  window_seconds: number;
  sample_count: number;
  transition_count: number;
  events: PortEvent[];
}
