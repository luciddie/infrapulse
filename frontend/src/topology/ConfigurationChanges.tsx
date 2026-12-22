import {useEffect,useState} from 'react';
import {ConfigV2Panel} from './ConfigV2Panel';

const statuses=['baseline','changed','unchanged','incompatible','error'] as const;
type Status=typeof statuses[number];
type Counts={added:number;removed:number;modified:number};
type Comparison={current_archive_uid:string;previous_archive_uid:string|null;device_uid:string;evaluated_at:string;status:Status;error_code:string|null;counts:Record<string,Counts>|null;totals:Counts|null};
type Summary={total:number;statuses:Record<Status,number>;evaluation_enabled:boolean};
type History={total:number;comparisons:Comparison[]};
const resources=[
 ['config_interfaces','Interfaces'],['config_bridges','Bridges'],
 ['config_bridge_ports','Bridge Ports'],['config_bridge_vlans','Bridge VLANs'],
 ['config_vlans','VLAN Interfaces'],['config_ipv4','IPv4 Addresses']
] as const;
const limit=20;
const tone=(status:Status)=>status==='changed'?'amber':status==='error'||status==='incompatible'?'red':status==='unchanged'?'green':'muted';
async function get<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch('/api/configuration-diffs'+path,{signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),headers:key?{'X-API-Key':key}:{},cache:'no-store'});
 if(!response.ok)throw Error(response.status===401||response.status===403?'Configuration changes require API authentication. Check Settings.':'Request failed ('+response.status+')');
 return response.json() as Promise<T>;
}
export function ConfigurationChanges({apiKey,revision}:{apiKey:string;revision:number}){
 const [draft,setDraft]=useState('');
 const [uid,setUid]=useState('');
 const [status,setStatus]=useState('');
 const [offset,setOffset]=useState(0);
 const [retry,setRetry]=useState(0);
 const [data,setData]=useState<{summary:Summary;history:History}|null>(null);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [validation,setValidation]=useState('');
 const [expanded,setExpanded]=useState<string|null>(null);
 function filter(){
  const value=draft.trim();
  if(value&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)){setValidation('Enter a valid device UUID.');return}
  setValidation('');setUid(value);setOffset(0);setExpanded(null);
 }
 useEffect(()=>{
  const controller=new AbortController();setBusy(true);setProblem('');setData(null);setExpanded(null);
  const scope=new URLSearchParams();if(uid)scope.set('device_uid',uid);
  const params=new URLSearchParams(scope);params.set('limit',String(limit));params.set('offset',String(offset));if(status)params.set('status',status);
  Promise.all([get<Summary>('/summary?'+scope,apiKey,controller.signal),get<History>('?'+params,apiKey,controller.signal)])
   .then(([summary,history])=>{if(!controller.signal.aborted)setData({summary,history})})
   .catch(e=>{if(!controller.signal.aborted)setProblem(e.message)})
   .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
  return()=>controller.abort();
 },[apiKey,revision,uid,status,offset,retry]);
 return <section>
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / CONFIGURATION HISTORY</span><h1>Configuration Changes</h1><p>Observed changes between authenticated snapshots. Metadata only; not a full configuration audit.</p></div>
  <ConfigV2Panel apiKey={apiKey} revision={revision}/>
  <form className="panel inventory-tools" onSubmit={e=>{e.preventDefault();filter()}}>
   <label>Device UUID<input aria-label="Filter change device UUID" value={draft} maxLength={36} onChange={e=>setDraft(e.target.value)} placeholder="All devices"/></label>
   <button type="submit">Apply device filter</button><button type="button" onClick={()=>{setDraft('');setUid('');setOffset(0);setValidation('');setExpanded(null)}}>Clear device filter</button>
   <label>Status<select aria-label="Filter comparison status" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);setExpanded(null)}}><option value="">All statuses</option>{statuses.map(s=><option key={s} value={s}>{s}</option>)}</select></label>
   {validation&&<p role="alert">{validation}</p>}
  </form>
  {busy&&<p role="status">Loading configuration changes...</p>}
  {problem&&<div className="panel"><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry changes</button></div>}
  {data&&<>
   <p className="muted">Automatic evaluation configured: {data.summary.evaluation_enabled?'enabled':'disabled'}. This is not a live health check.</p>
   <div className="metrics">{statuses.map(s=><article key={s} className="metric panel"><div><strong className={tone(s)}>{data.summary.statuses[s]}</strong><span>{s}</span></div></article>)}</div>
   <section className="panel workspace-table"><h2>Comparison history</h2><p>{data.history.total} matching comparisons</p>
    {data.history.comparisons.length===0&&<p>No configuration comparisons on this page.</p>}
    {data.history.comparisons.map(c=><article className="audit-entry" key={c.current_archive_uid} style={{overflowWrap:'anywhere'}}>
      <strong className={tone(c.status)}>{c.status}</strong><small>Evaluated: {new Date(c.evaluated_at).toLocaleString()}</small>
      <small>Device: {c.device_uid}</small><small>Previous: {c.previous_archive_uid??'None'}</small><small>Current: {c.current_archive_uid}</small>
      {c.error_code&&<span>Reason: {c.error_code.replaceAll('_',' ')}</span>}
      {c.totals&&c.counts?<><span><b className="green">+{c.totals.added} added</b> · <b className="red">−{c.totals.removed} removed</b> · {c.totals.modified} modified</span>
      <button aria-expanded={expanded===c.current_archive_uid} onClick={()=>setExpanded(old=>old===c.current_archive_uid?null:c.current_archive_uid)}>{expanded===c.current_archive_uid?'Hide resource counts':'Show resource counts'}</button>
      {expanded===c.current_archive_uid&&<div>{resources.map(([key,label])=>{const counts=c.counts?.[key];return counts?<div key={key} className="audit-entry"><strong>{label}</strong><span>+{counts.added} added · −{counts.removed} removed · {counts.modified} modified</span></div>:null})}</div>}</>:<span className="muted">No comparable change counts.</span>}
    </article>)}
    <div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous comparisons</button><button disabled={offset+limit>=data.history.total||offset+limit>1000000} onClick={()=>setOffset(n=>n+limit)}>Next comparisons</button></div>
   </section>
  </>}
  <p className="muted">Detailed values require the trusted operator CLI and explicit private export. No changes are applied to network devices.</p>
 </section>;
}
