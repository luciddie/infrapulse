import type {Kind, Passive, Probe, Correlation, HistoryEntry, HistoryPage} from './types';

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const validUid = (uid: string): boolean => uuidPattern.test(uid);
function path(uid: string): string {
 if (!validUid(uid)) throw new Error('Invalid device UUID');
 return '/api/diagnostics/devices/' + encodeURIComponent(uid);
}
export class DiagnosticError extends Error {
 constructor(message: string, public readonly uncertain = false) { super(message); }
}
async function request<T>(url: string, key: string, signal: AbortSignal, body?: object): Promise<T> {
 if (!key.trim()) throw new DiagnosticError('Enter an API key in Settings.');
 const mutation = body !== undefined;
 let response: Response;
 try {
  response = await fetch(url, {method: mutation ? 'POST' : 'GET',
   headers: {'X-API-Key': key, ...(mutation ? {'Content-Type': 'application/json'} : {})},
   signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
   cache: 'no-store', redirect: 'error', ...(mutation ? {body: JSON.stringify(body)} : {})});
 } catch {
  throw new DiagnosticError(mutation ? 'Request outcome unknown. Check history before retrying; a probe may have run.' : 'Diagnostics connection unavailable.', mutation);
 }
 if (!response.ok) {
  const messages: Record<number,string> = {
   401: 'API key required or incorrect.', 403: 'Diagnostics unavailable or target not permitted.',
   404: 'Requested device, service or history entry not found.', 409: 'Target changed. Refresh evidence.',
   422: 'Unsupported diagnostic request or invalid filter.', 429: 'Probe rate or capacity limit reached.',
   503: 'Diagnostic service unavailable.'};
  const uncertain = mutation && response.status >= 500;
  throw new DiagnosticError(uncertain ? 'Request outcome unknown. Check history before retrying; a probe may have run.' :
   messages[response.status] ?? 'Diagnostic request failed (' + response.status + ').', uncertain);
 }
 try { return await response.json() as T; }
 catch { throw new DiagnosticError(mutation ? 'Response unreadable. Check history before retrying.' : 'Invalid diagnostic response.', mutation); }
}
function probeBody(serviceId: number | null) {
 if (serviceId !== null && (!Number.isSafeInteger(serviceId) || serviceId < 1)) throw new DiagnosticError('Invalid service ID');
 return {confirm: true, ...(serviceId === null ? {} : {service_id: serviceId})};
}
export const fetchPassive = (uid: string, key: string, signal: AbortSignal) =>
 request<Passive>(path(uid), key, signal);
export const fetchCorrelation = (uid: string, key: string, signal: AbortSignal) =>
 request<Correlation>(path(uid) + '/correlation', key, signal);
export const runProbe = (uid: string, key: string, signal: AbortSignal, serviceId: number | null) =>
 request<Probe>(path(uid) + '/probes', key, signal, probeBody(serviceId));
export function saveSnapshot(uid: string, key: string, signal: AbortSignal, kind: Exclude<Kind,'active'>) {
 return request<HistoryEntry>(path(uid) + '/history', key, signal, {kind});
}
export function saveActiveSnapshot(uid: string, key: string, signal: AbortSignal, serviceId: number | null) {
 return request<HistoryEntry>(path(uid) + '/history', key, signal, {kind:'active', probe:probeBody(serviceId)});
}
export function fetchHistory(uid: string, key: string, signal: AbortSignal, kind?: Kind, before?: string) {
 const params = new URLSearchParams({limit:'20'});
 if (kind) params.set('kind',kind);
 if (before) {if (!validUid(before)) throw new DiagnosticError('Invalid history cursor'); params.set('before',before);}
 return request<HistoryPage>(path(uid) + '/history?' + params, key, signal);
}
export function fetchHistoryEntry(uid: string, runUid: string, key: string, signal: AbortSignal) {
 if (!validUid(runUid)) throw new DiagnosticError('Invalid history entry UUID');
 return request<HistoryEntry>(path(uid) + '/history/' + encodeURIComponent(runUid), key, signal);
}
