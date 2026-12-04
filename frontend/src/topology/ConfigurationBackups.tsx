import {useEffect,useState} from 'react';

type Archive={archive_uid:string;attempt_id:string;device_uid:string;expected_ip:string;schema_version:number;started_at:string;finished_at:string;payload_size:number};
type Attempt={attempt_id:string;device_uid:string;expected_ip:string;started_at:string;finished_at:string|null;outcome:string;error_code:string|null};
type Summary={total_archives:number;payload_bytes:number;last_archive_at:string|null;archived_devices:number;successful_attempts:number;failed_attempts:number;running_attempts:number};
type ArchivePage={total:number;archives:Archive[]};
type AttemptPage={total:number;attempts:Attempt[]};
const limit=20;
const date=(v:string|null)=>v?new Date(v).toLocaleString():'—';
const bytes=(v:number)=>v>=1048576?(v/1048576).toFixed(2)+' MiB':v>=1024?(v/1024).toFixed(1)+' KiB':v+' B';
async function get<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch('/api/configuration-backups'+path,{signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),headers:key?{'X-API-Key':key}:{},cache:'no-store'});
 if(!response.ok)throw Error(response.status===401||response.status===403?'Configuration backups require API authentication. Check Settings.':'Request failed ('+response.status+')');
 return response.json() as Promise<T>;
}
export function ConfigurationBackups({apiKey,revision}:{apiKey:string;revision:number}){
 const [draft,setDraft]=useState('');
 const [uid,setUid]=useState('');
 const [outcome,setOutcome]=useState('');
 const [archiveOffset,setArchiveOffset]=useState(0);
 const [attemptOffset,setAttemptOffset]=useState(0);
 const [retry,setRetry]=useState(0);
 const [data,setData]=useState<{summary:Summary;archives:ArchivePage;attempts:AttemptPage}|null>(null);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [validation,setValidation]=useState('');
 function applyFilter(){
  const value=draft.trim();
  if(value&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)){setValidation('Enter a valid device UUID.');return}
  setValidation('');setUid(value);setArchiveOffset(0);setAttemptOffset(0);
 }
 useEffect(()=>{
  const controller=new AbortController();setBusy(true);setProblem('');setData(null);
  const scope=new URLSearchParams();if(uid)scope.set('device_uid',uid);
  const archives=new URLSearchParams(scope);archives.set('limit',String(limit));archives.set('offset',String(archiveOffset));
  const attempts=new URLSearchParams(scope);attempts.set('limit',String(limit));attempts.set('offset',String(attemptOffset));if(outcome)attempts.set('outcome',outcome);
  Promise.all([get<Summary>('/summary?'+scope,apiKey,controller.signal),get<ArchivePage>('/archives?'+archives,apiKey,controller.signal),get<AttemptPage>('/attempts?'+attempts,apiKey,controller.signal)])
   .then(([summary,archives,attempts])=>{if(!controller.signal.aborted)setData({summary,archives,attempts})})
   .catch(e=>{if(!controller.signal.aborted)setProblem(e.message)})
   .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
  return()=>controller.abort();
 },[apiKey,revision,uid,outcome,archiveOffset,attemptOffset,retry]);
 return <section>
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / CONFIGURATION HISTORY</span><h1>Configuration Backups</h1><p>Encrypted RouterOS configuration snapshots. Metadata only; not full restore backups.</p></div>
  <form className="panel inventory-tools" onSubmit={e=>{e.preventDefault();applyFilter()}}>
   <label>Device UUID<input aria-label="Filter backup device UUID" value={draft} maxLength={36} onChange={e=>setDraft(e.target.value)} placeholder="All devices"/></label>
   <button type="submit">Apply device filter</button><button type="button" onClick={()=>{setDraft('');setUid('');setValidation('');setArchiveOffset(0);setAttemptOffset(0)}}>Clear device filter</button>
   {validation&&<p role="alert">{validation}</p>}
  </form>
  {busy&&<p role="status">Loading configuration backups...</p>}
  {problem&&<div className="panel"><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry backups</button></div>}
  {data&&<>
   <div className="metrics">{[['Archives',String(data.summary.total_archives)],['Archived devices',String(data.summary.archived_devices)],['Snapshot payload',bytes(data.summary.payload_bytes)],['Failed attempts',String(data.summary.failed_attempts)],['Running attempts',String(data.summary.running_attempts)]].map(([label,value])=><article key={label} className="metric panel"><div><strong>{value}</strong><span>{label}</span></div></article>)}</div>
   <p className="muted">Last archive: {date(data.summary.last_archive_at)} · {data.summary.successful_attempts} successful attempts. Payload size excludes encryption and database overhead.</p>
   <section className="panel workspace-table"><h2>Encrypted archives</h2><p>{data.archives.total} matching archives</p>
    {data.archives.archives.length===0&&<p>No configuration archives on this page.</p>}
    {data.archives.archives.map(a=><article className="audit-entry" key={a.archive_uid} style={{overflowWrap:'anywhere'}}><strong>{a.expected_ip} · Schema {a.schema_version}</strong><span>{bytes(a.payload_size)} · Encrypted archive</span><small>Captured: {date(a.started_at)} — {date(a.finished_at)}</small><small>Device: {a.device_uid}</small><small>Archive: {a.archive_uid}</small></article>)}
    <div className="actions"><button disabled={archiveOffset===0} onClick={()=>setArchiveOffset(n=>Math.max(0,n-limit))}>Previous archives</button><button disabled={archiveOffset+limit>=data.archives.total} onClick={()=>setArchiveOffset(n=>n+limit)}>Next archives</button></div>
   </section>
  </>}
  <section className="panel workspace-table"><h2>Backup attempts</h2><label>Outcome<select aria-label="Filter backup outcome" value={outcome} onChange={e=>{setOutcome(e.target.value);setAttemptOffset(0)}}><option value="">All outcomes</option><option value="success">Success</option><option value="error">Error</option><option value="running">Running</option></select></label>
   {data&&<><p>{data.attempts.total} matching attempts</p>{data.attempts.attempts.length===0&&<p>No backup attempts on this page.</p>}
    {data.attempts.attempts.map(a=><article className="audit-entry" key={a.attempt_id} style={{overflowWrap:'anywhere'}}><strong className={a.outcome==='error'?'red':a.outcome==='success'?'green':''}>{a.expected_ip} · {a.outcome}</strong><small>Device: {a.device_uid}</small><small>Started: {date(a.started_at)}</small><small>Finished: {date(a.finished_at)}</small>{a.error_code&&<span>Error: {a.error_code.replaceAll('_',' ')}</span>}</article>)}
    <div className="actions"><button disabled={attemptOffset===0} onClick={()=>setAttemptOffset(n=>Math.max(0,n-limit))}>Previous attempts</button><button disabled={attemptOffset+limit>=data.attempts.total} onClick={()=>setAttemptOffset(n=>n+limit)}>Next attempts</button></div></>}
  </section>
  <p className="muted">Use the trusted operator CLI to verify or export a snapshot. No capture, decrypt, restore or deletion actions are available here. A successful capture does not prove a restorable configuration.</p>
 </section>;
}
