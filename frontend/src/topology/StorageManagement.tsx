import {useEffect,useState} from 'react';

type Dataset={dataset:string;configured:boolean;enabled:boolean;retention_days:number|null;keep_latest:number|null;minimum_retention_days:number;minimum_keep_latest:number;apply_supported:boolean};
type Policy={enabled:boolean;mode:string;interval_seconds:number;batch_size:number;datasets:Dataset[];excluded:string[];audit_capacity:number};
type Relation={relation:string;total_bytes:number;heap_bytes:number;index_bytes:number;estimated_rows:number|null};
type Summary={observed_at:string;total_bytes:number;relations:Relation[];missing_relations:string[];audit_count:number;audit_capacity:number};
type Result={dataset:string;mode:string;outcome:string;cutoff_at?:string;candidate_count?:number;deleted_count?:number;batch_limit_reached?:boolean;error_code?:string|null};
type Status={enabled:boolean;mode:string;running:boolean;leader_last_observed:boolean;seconds_until_due:number|null;last_result:Result|null};
type Preview=Result&{batch_size:number;apply_supported:boolean;advisory_only:boolean};
type Run={run_uid:string;dataset:string;cutoff_at:string;started_at:string;finished_at:string;batch_size:number;deleted_count:number;outcome:string;error_code:string|null};
type History={total:number;runs:Run[]};
const limit=20;
const number=(n:number)=>n.toLocaleString();
const label=(s:string)=>s.replaceAll('_',' ');
const local=(s:string)=>new Date(s).toLocaleString();
function bytes(n:number){
 if(!Number.isFinite(n)||n<0)return 'Unknown';
 const units=['B','KiB','MiB','GiB','TiB','PiB'];
 let i=0;while(n>=1024&&i<units.length-1){n/=1024;i++}
 return n.toLocaleString(undefined,{maximumFractionDigits:i?2:0})+' '+units[i];
}
async function request<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch('/api/storage'+path,{method:'GET',cache:'no-store',signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),headers:key?{'X-API-Key':key}:{}});
 if(response.status===401||response.status===403)throw Error('Storage management requires API authentication. Check Settings.');
 if(response.status===409)throw Error('Retention dataset not enabled.');
 if(!response.ok)throw Error('Storage request unavailable ('+response.status+').');
 return response.json() as Promise<T>;
}
export function StorageManagement({apiKey,revision}:{apiKey:string;revision:number}){
 const [overview,setOverview]=useState<{policy:Policy;summary:Summary;status:Status}|null>(null);
 const [history,setHistory]=useState<History|null>(null);
 const [error,setError]=useState('');
 const [historyError,setHistoryError]=useState('');
 const [busy,setBusy]=useState(true);
 const [historyBusy,setHistoryBusy]=useState(true);
 const [retry,setRetry]=useState(0);
 const [historyRetry,setHistoryRetry]=useState(0);
 const [filter,setFilter]=useState('');
 const [offset,setOffset]=useState(0);
 const [selected,setSelected]=useState('');
 const [previewRequest,setPreviewRequest]=useState<{dataset:string;serial:number}|null>(null);
 const [preview,setPreview]=useState<Preview|null>(null);
 const [previewError,setPreviewError]=useState('');
 const [previewBusy,setPreviewBusy]=useState(false);
 useEffect(()=>{
  const c=new AbortController();setOverview(null);setBusy(true);setError('');setPreviewRequest(null);setPreview(null);setPreviewError('');setPreviewBusy(false);
  Promise.all([request<Policy>('/policy',apiKey,c.signal),request<Summary>('/summary',apiKey,c.signal),request<Status>('/status',apiKey,c.signal)])
   .then(([policy,summary,status])=>{if(!c.signal.aborted){setOverview({policy,summary,status});setSelected(old=>policy.datasets.some(d=>d.enabled&&d.dataset===old)?old:policy.datasets.find(d=>d.enabled)?.dataset??'')}})
   .catch(e=>{if(!c.signal.aborted)setError(e.message)})
   .finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,retry]);
 useEffect(()=>{
  const c=new AbortController();setHistory(null);setHistoryBusy(true);setHistoryError('');
  const query=new URLSearchParams({limit:String(limit),offset:String(offset)});if(filter)query.set('dataset',filter);
  request<History>('/runs?'+query,apiKey,c.signal).then(r=>{if(!c.signal.aborted)setHistory(r)})
   .catch(e=>{if(!c.signal.aborted)setHistoryError(e.message)})
   .finally(()=>{if(!c.signal.aborted)setHistoryBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,historyRetry,filter,offset]);
 useEffect(()=>{
  if(!previewRequest)return;
  const c=new AbortController();setPreviewBusy(true);setPreview(null);setPreviewError('');
  request<Preview>('/preview/'+encodeURIComponent(previewRequest.dataset),apiKey,c.signal)
   .then(r=>{if(!c.signal.aborted)setPreview(r)})
   .catch(e=>{if(!c.signal.aborted)setPreviewError(e.message)})
   .finally(()=>{if(!c.signal.aborted)setPreviewBusy(false)});
  return()=>c.abort();
 },[previewRequest,apiKey]);
 const summary=overview?.summary,policy=overview?.policy,status=overview?.status;
 const relations=summary?[...summary.relations].sort((a,b)=>b.total_bytes-a.total_bytes||a.relation.localeCompare(b.relation)):[];
 const largest=relations[0]?.total_bytes??0;
 return <section className="storage-workspace">
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / DATA LIFECYCLE</span><h1>Storage Management</h1><p>Inspect database history, retention policies and cleanup audit. No deletion or configuration changes are available through this interface.</p></div>
  {busy&&<p role="status">Loading storage overview...</p>}
  {error&&<section className="panel"><p role="alert">{error}</p><button onClick={()=>setRetry(n=>n+1)}>Retry storage overview</button></section>}
  {summary&&policy&&status&&<>
   <div className="metrics"><article className="metric panel"><div><strong>{bytes(summary.total_bytes)}</strong><span>Tracked history size</span></div></article><article className="metric panel"><div><strong>{relations.length}</strong><span>Tracked relations</span></div></article><article className="metric panel"><div><strong>{policy.enabled?label(policy.mode):'Disabled'}</strong><span>Configured retention</span></div></article><article className="metric panel"><div><strong>{number(summary.audit_count)}</strong><span>Audit runs / {number(summary.audit_capacity)}</span></div></article></div>
   <section className="panel workspace-table"><h2>Storage breakdown</h2><p className="muted">Observed {local(summary.observed_at)}. PostgreSQL estimates row counts; unknown estimates are not zero. Total includes indexes and auxiliary storage. This is not free disk space. Deleting rows does not guarantee immediate disk reclamation.</p>
    {!!summary.missing_relations.length&&<p role="alert">Missing relations: {summary.missing_relations.join(', ')}</p>}
    <div className="storage-table-scroll"><table aria-label="Tracked relation sizes"><thead><tr><th>Relation</th><th>Total size</th><th>Heap</th><th>Indexes</th><th>Estimated rows</th></tr></thead><tbody>{relations.map(r=><tr key={r.relation}><th scope="row">{label(r.relation)}<div className="storage-bar" aria-hidden="true"><span style={{width:largest?Math.min(100,Math.max(0,r.total_bytes/largest*100))+'%':'0%'}}/></div></th><td>{bytes(r.total_bytes)}</td><td>{bytes(r.heap_bytes)}</td><td>{bytes(r.index_bytes)}</td><td>{r.estimated_rows===null?'Unknown':number(r.estimated_rows)}</td></tr>)}</tbody></table></div>
   </section>
   <section className="panel workspace-table"><h2>Retention policy</h2><p>Deployment-managed configuration · {policy.interval_seconds}s between batches · maximum {policy.batch_size} rows per batch.</p><p className="muted">Apply is irreversible and only available for explicitly supported datasets. Preview-only datasets cannot be automatically deleted.</p>
    <div className="storage-table-scroll"><table aria-label="Retention dataset policies"><thead><tr><th>Dataset</th><th>Configured days</th><th>Keep latest</th><th>Minimum days / rows</th><th>State</th></tr></thead><tbody>{policy.datasets.map(d=><tr key={d.dataset}><th scope="row">{label(d.dataset)}</th><td>{d.retention_days??'—'}</td><td>{d.keep_latest??'—'}</td><td>{d.minimum_retention_days} / {d.minimum_keep_latest}</td><td>{d.enabled?'Enabled':d.configured?'Disabled':'Not configured'} · {d.apply_supported?'Apply supported':'Preview only'}</td></tr>)}</tbody></table></div>
    <p>Excluded: {policy.excluded.map(label).join(', ')}.</p>
   </section>
   <section className="panel workspace-table"><h2>Scheduler status</h2><p>Local process: {status.running?'Running':'Stopped'} · leadership last observed: {status.leader_last_observed?'Yes':'No'}.</p><p>Next local due: {status.seconds_until_due===null?'Unavailable':status.seconds_until_due+'s (snapshot)'}. Refresh for current state.</p>
    {status.last_result?<article className="audit-entry"><strong>Last local result: {label(status.last_result.dataset)} · {status.last_result.outcome}</strong><small>Mode: {label(status.last_result.mode)} · Candidates: {status.last_result.candidate_count??'—'} · Deleted: {status.last_result.deleted_count??'—'}</small>{status.last_result.error_code&&<small>Code: {status.last_result.error_code}</small>}</article>:<p>No local run recorded.</p>}
    {summary.audit_count>=summary.audit_capacity&&<p role="alert">Retention audit capacity reached. Apply cannot continue until reviewed by an operator.</p>}
   </section>
   <section className="panel workspace-table"><h2>Dry-run preview</h2><p>Advisory bounded candidates only. No deletion occurs; results are not a reservation or a prediction of reclaimed bytes.</p>
    <div className="inventory-tools"><label>Preview dataset<select value={selected} disabled={!policy.enabled||!policy.datasets.some(d=>d.enabled)} onChange={e=>{setSelected(e.target.value);setPreviewRequest(null);setPreview(null);setPreviewError('');setPreviewBusy(false)}}><option value="">Select dataset</option>{policy.datasets.filter(d=>d.enabled).map(d=><option key={d.dataset} value={d.dataset}>{label(d.dataset)}</option>)}</select></label><button disabled={!policy.enabled||!selected||previewBusy} onClick={()=>setPreviewRequest(old=>({dataset:selected,serial:(old?.serial??0)+1}))}>Run dry-run preview</button></div>
    {!policy.enabled&&<p>Retention is disabled. Preview requires an enabled deployment policy.</p>}{previewBusy&&<p role="status">Loading preview...</p>}{previewError&&<p role="alert">{previewError}</p>}
    {preview&&<article className="audit-entry"><strong>{label(preview.dataset)} · {preview.candidate_count??0}{preview.batch_limit_reached?'+':''} candidate rows</strong><small>Cutoff: {preview.cutoff_at?local(preview.cutoff_at):'Unavailable'} · Limit: {preview.batch_size}</small><small>{preview.apply_supported?'Apply supported by server':'Preview only — apply unavailable'}. Deleted: 0.</small>{preview.batch_limit_reached&&<small>Batch limit reached; additional candidates may exist.</small>}</article>}
   </section>
  </>}
  <section className="panel workspace-table"><h2>Cleanup history</h2><p>Durable committed apply-run metadata. Dry-run previews do not create audit records.</p><label>Filter cleanup dataset<select value={filter} onChange={e=>{setFilter(e.target.value);setOffset(0)}}><option value="">All datasets</option>{policy?.datasets.map(d=><option key={d.dataset} value={d.dataset}>{label(d.dataset)}</option>)}</select></label>
   {historyBusy&&<p role="status">Loading cleanup history...</p>}{historyError&&<><p role="alert">{historyError}</p><button onClick={()=>setHistoryRetry(n=>n+1)}>Retry cleanup history</button></>}
   {history&&<><p>{number(history.total)} recorded runs</p>{history.runs.map(r=><article className="audit-entry" key={r.run_uid}><strong>{label(r.dataset)} · {r.outcome}</strong><small>Finished: {local(r.finished_at)} · Deleted: {r.deleted_count} / {r.batch_size}</small><small>Cutoff: {local(r.cutoff_at)} · Run: {r.run_uid}</small>{r.error_code&&<small>Code: {r.error_code}</small>}</article>)}<div className="pagination"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous cleanup runs</button><button disabled={offset+limit>=history.total} onClick={()=>setOffset(n=>n+limit)}>Next cleanup runs</button></div></>}
  </section>
 </section>;
}
