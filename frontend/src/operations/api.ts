export type OperationsOverview = {
 observed_at: string;
 devices: {total:number;online:number;offline:number;unknown:number};
 services: {total:number;enabled:number;disabled:number;recorded_healthy:number;recorded_failed:number;unknown:number};
 open_incidents: {device:number;service:number;port:number};
 recent_snapshots: {run_uid:string;device_uid:string;kind:'passive'|'active'|'correlation';created_at:string;observed_at:string;schema_version:number}[];
 recent_snapshots_truncated:boolean;
};
export async function fetchOverview(key:string,signal:AbortSignal):Promise<OperationsOverview>{
 if(!key.trim())throw Error('Enter an API key in Settings to use Operations.');
 const response=await fetch('/api/operations/overview',{method:'GET',headers:{'X-API-Key':key},
  cache:'no-store',redirect:'error',signal:AbortSignal.any([signal,AbortSignal.timeout(15000)])});
 if(response.status===401||response.status===403)throw Error('Operations requires API authentication. Check Settings.');
 if(!response.ok)throw Error('Operations overview unavailable ('+response.status+').');
 return response.json() as Promise<OperationsOverview>;
}
