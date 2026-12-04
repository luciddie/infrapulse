import type {TopologyPageData, InterfacePage, PortHistory, PortEvents} from './types';

export const PAGE_SIZE = 100;

async function get<T>(path: string, key: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method: 'GET',
    signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    headers: key ? {'X-API-Key': key} : {},
    cache: 'no-store',
    redirect: 'error',
  });
  if (!response.ok) {
    if (response.status === 401) throw new Error('API key required or incorrect');
    if (response.status === 413) throw new Error('Topology exceeds the server projection limit');
    if (response.status === 404) throw new Error('Requested topology resource not found');
    throw new Error('Topology request failed (' + response.status + ')');
  }
  return response.json() as Promise<T>;
}

function offsetParam(offset: number): string {
  if (!Number.isSafeInteger(offset) || offset < 0) throw new Error('Invalid page offset');
  return String(offset);
}

export function fetchTopologyPage(key: string, signal: AbortSignal,
                                  offset = 0, includeStale = true): Promise<TopologyPageData> {
  const params = new URLSearchParams({
    limit: String(PAGE_SIZE),
    offset: offsetParam(offset),
    include_stale: String(includeStale),
  });
  return get<TopologyPageData>('/api/topology/graph?' + params, key, signal);
}

export function fetchInterfacePage(deviceId: number, key: string, signal: AbortSignal,
                                   offset = 0): Promise<InterfacePage> {
  if (!Number.isSafeInteger(deviceId) || deviceId < 1) throw new Error('Invalid device ID');
  const params = new URLSearchParams({limit: String(PAGE_SIZE), offset: offsetParam(offset)});
  return get<InterfacePage>('/api/devices/' + deviceId + '/interfaces?' + params, key, signal);
}

export function fetchPortHistory(id: number, key: string, signal: AbortSignal, offset = 0): Promise<PortHistory> {
  if (!Number.isSafeInteger(id) || id < 1) throw new Error('Invalid interface ID');
  return get<PortHistory>('/api/interfaces/' + id + '/history?limit=100&offset=' + offsetParam(offset), key, signal);
}
export function fetchPortEvents(id: number, key: string, signal: AbortSignal): Promise<PortEvents> {
  if (!Number.isSafeInteger(id) || id < 1) throw new Error('Invalid interface ID');
  return get<PortEvents>('/api/interfaces/' + id + '/port-events?window_seconds=600', key, signal);
}
