import {useEffect,useRef,useState} from 'react';

const states=['scheduled','active','ended','cancelled'] as const;
type State=typeof states[number];
type WindowRecord={window_uid:string;starts_at:string;ends_at:string;effective_ends_at:string;cancelled_at:string|null;reason:string;target_type:'device'|'group';source_group_name:string|null;state:State;effective:boolean;target_count:number;device_uids:string[]};
type Summary={enabled:boolean;server_time:string;states:Record<State,number>;suppression_count:number;limits:{windows:number;pending_windows:number;targets_per_window:number;suppressions:number}};
type Audit={suppression_uid:string;window_uid:string;device_uid:string;event_kind:string;event_ref:string;event_at:string;decided_at:string;matched_at:string};
type Group={id:number;name:string;device_count:number};
type Payload={target_type:'device'|'group';device_uid?:string;group_id?:number;starts_at:string|null;ends_at:string;reason:string};
const limit=20;
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const local=(v:string)=>new Date(v).toLocaleString();
const iso=(v:string)=>new Date(v).toISOString();
const label=(v:string)=>v.replaceAll('_',' ');
async function request<T>(path:string,key:string,signal:AbortSignal,body?:object):Promise<T>{
 const response=await fetch(path,{signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),cache:'no-store',headers:{...(key?{'X-API-Key':key}:{}),...(body?{'Content-Type':'application/json'}:{})},...(body?{method:'POST',body:JSON.stringify(body)}:{})});
 if(!response.ok){
  if(response.status===401||response.status===403)throw Error('Maintenance requires API authentication. Check Settings.');
  const result=await response.json().catch(()=>null);
  const detail=typeof result?.detail==='string'?label(result.detail):'Check input and server state';
  throw Error('Request failed ('+response.status+'): '+detail);
 }
 return response.json() as Promise<T>;
}
export function Maintenance({apiKey,revision}:{apiKey:string;revision:number}){
 const [summary,setSummary]=useState<Summary|null>(null);
 const [windows,setWindows]=useState<{total:number;windows:WindowRecord[]}|null>(null);
 const [audit,setAudit]=useState<{total:number;suppressions:Audit[]}|null>(null);
 const [groups,setGroups]=useState<Group[]>([]);
 const [groupError,setGroupError]=useState('');
 const [state,setState]=useState('');
 const [deviceFilter,setDeviceFilter]=useState('');
 const [offset,setOffset]=useState(0);
 const [auditOffset,setAuditOffset]=useState(0);
 const [kind,setKind]=useState('');
 const [retry,setRetry]=useState(0);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(true);
 const [target,setTarget]=useState<'device'|'group'>('device');
 const [device,setDevice]=useState('');
 const [group,setGroup]=useState('');
 const [immediate,setImmediate]=useState(true);
 const [start,setStart]=useState('');
 const [end,setEnd]=useState('');
 const [reason,setReason]=useState('');
 const [draft,setDraft]=useState<Payload|null>(null);
 const [cancel,setCancel]=useState<WindowRecord|null>(null);
 const [mutation,setMutation]=useState(false);
 const [notice,setNotice]=useState('');
 const [formError,setFormError]=useState('');
 const operation=useRef<AbortController|null>(null);
 const inFlight=useRef(false);
 useEffect(()=>()=>{operation.current?.abort()},[]);
 useEffect(()=>{setDraft(null);setCancel(null);operation.current?.abort();setNotice('');setFormError('')},[apiKey]);
 useEffect(()=>{
  const controller=new AbortController();setBusy(true);setError('');setSummary(null);setWindows(null);setAudit(null);
  if(deviceFilter&&!uuid.test(deviceFilter)){setError('Enter a valid device UUID filter.');setBusy(false);return()=>controller.abort()}
  const scope=new URLSearchParams();if(deviceFilter)scope.set('device_uid',deviceFilter);
  const w=new URLSearchParams(scope);w.set('limit',String(limit));w.set('offset',String(offset));if(state)w.set('state',state);
  const a=new URLSearchParams(scope);a.set('limit',String(limit));a.set('offset',String(auditOffset));if(kind)a.set('event_kind',kind);
  Promise.all([request<Summary>('/api/maintenance/summary?'+scope,apiKey,controller.signal),request<{total:number;windows:WindowRecord[]}>('/api/maintenance/windows?'+w,apiKey,controller.signal),request<{total:number;suppressions:Audit[]}>('/api/maintenance/suppressions?'+a,apiKey,controller.signal)])
   .then(([s,w,a])=>{if(!controller.signal.aborted){setSummary(s);setWindows(w);setAudit(a)}})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message)})
   .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
  return()=>controller.abort();
 },[apiKey,revision,retry,state,deviceFilter,offset,auditOffset,kind]);
 useEffect(()=>{
  const controller=new AbortController();setGroups([]);setGroupError('');
  if(target==='group'&&summary?.enabled){
   request<{groups:Group[]}>('/api/groups',apiKey,controller.signal).then(r=>{if(!controller.signal.aborted)setGroups(r.groups)})
    .catch(()=>{if(!controller.signal.aborted)setGroupError('Group inventory unavailable. Refresh before selecting a group.')});
  }
  return()=>controller.abort();
 },[target,summary?.enabled,apiKey,revision,retry]);
 function preview(){
  setFormError('');setNotice('');
  const chosen=groups.find(g=>String(g.id)===group);
  if(target==='device'&&!uuid.test(device.trim())){setFormError('Enter a valid device UUID.');return}
  if(target==='group'&&(!chosen||chosen.device_count<1||chosen.device_count>(summary?.limits.targets_per_window??256))){setFormError('Select a nonempty group within the target limit.');return}
  const now=Date.now(),s=immediate?now:Date.parse(start),e=Date.parse(end);
  if(!Number.isFinite(s)||!Number.isFinite(e)||s<now||e<=s||e-s>7*86400000||s-now>90*86400000){setFormError('Choose a future end and a window up to 7 days, starting within 90 days.');return}
  if(!reason.trim()||reason.length>255||/[\u0000-\u001f\u007f]/.test(reason)){setFormError('Enter a printable reason (1–255 characters).');return}
  setDraft({target_type:target,...(target==='device'?{device_uid:device.trim()}:{group_id:Number(group)}),starts_at:immediate?null:iso(start),ends_at:iso(end),reason:reason.trim()});setCancel(null);
 }
 async function mutate(){
  if(inFlight.current||(!draft&&!cancel)||!summary?.enabled)return;
  inFlight.current=true;setMutation(true);setFormError('');setNotice('');
  const controller=new AbortController();operation.current=controller;
  try{
   const result=await request<WindowRecord>(draft?'/api/maintenance/windows':'/api/maintenance/windows/'+encodeURIComponent(cancel!.window_uid)+'/cancel',apiKey,controller.signal,draft??{});
   if(!controller.signal.aborted){setNotice((draft?'Created':'Cancelled')+' maintenance window '+result.window_uid);setDraft(null);setCancel(null);setOffset(0);setRetry(n=>n+1)}
  }catch(e){if(!controller.signal.aborted){setFormError((e as Error).message+'. Refresh history before repeating a request; server outcome may be unknown.');setDraft(null);setCancel(null);setRetry(n=>n+1)}}
  finally{inFlight.current=false;setMutation(false);operation.current=null}
 }
 return <section className="maintenance-workspace">
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / PLANNED WORK</span><h1>Maintenance Mode</h1><p>Suppress scoped notifications, not monitoring. Checks, incident history and configuration collection continue.</p></div>
  {busy&&<p role="status">Loading maintenance...</p>}
  {error&&<div className="panel"><p role="alert">{error}</p><button onClick={()=>setRetry(n=>n+1)}>Retry maintenance</button></div>}
  {summary&&<><p className="muted">Policy configured: {summary.enabled?'enabled':'disabled — history only'}. Server time: {local(summary.server_time)}. Refresh for current state.</p>
   <div className="metrics">{states.map(s=><article className="metric panel" key={s}><div><strong>{summary.states[s]}</strong><span>{s}</span></div></article>)}<article className="metric panel"><div><strong>{summary.suppression_count}</strong><span>Suppression decisions</span></div></article></div>
   {summary.enabled&&<section className="panel workspace-table"><h2>Schedule maintenance</h2><p>Only selected device UUIDs are affected. Group membership is captured at creation, not dynamically updated.</p>
    <form className="maintenance-form" onSubmit={e=>{e.preventDefault();preview()}}>
     <fieldset disabled={mutation||draft!==null||cancel!==null}>
      <label>Target type<select value={target} onChange={e=>{setTarget(e.target.value as 'device'|'group');setGroup('')}}><option value="device">Device UUID</option><option value="group">Device group</option></select></label>
      {target==='device'?<label>Device UUID<input required value={device} maxLength={36} onChange={e=>setDevice(e.target.value)} placeholder="Inventory device UUID"/></label>:<label>Device group<select required value={group} onChange={e=>setGroup(e.target.value)}><option value="">Select group</option>{groups.map(g=><option key={g.id} value={g.id} disabled={g.device_count===0||g.device_count>summary.limits.targets_per_window}>{g.name} ({g.device_count} devices)</option>)}</select>{groupError&&<span role="alert">{groupError}</span>}</label>}
      <label className="maintenance-check"><input type="checkbox" checked={immediate} onChange={e=>setImmediate(e.target.checked)}/>Start immediately (server time)</label>
      {!immediate&&<label>Start (local time)<input required type="datetime-local" value={start} onChange={e=>setStart(e.target.value)}/></label>}
      <label>End (local time)<input required type="datetime-local" value={end} onChange={e=>setEnd(e.target.value)}/></label>
      <label>Maintenance reason<input required maxLength={255} value={reason} onChange={e=>setReason(e.target.value)}/></label>
      <button type="submit">Review maintenance window</button>
     </fieldset>
    </form>
   </section>}
   <section className="panel workspace-table"><h2>Maintenance windows</h2><div className="inventory-tools">
    <label>Filter window state<select value={state} onChange={e=>{setState(e.target.value);setOffset(0)}}><option value="">All states</option>{states.map(s=><option key={s} value={s}>{s}</option>)}</select></label>
    <label>Filter device UUID<input value={deviceFilter} maxLength={36} onChange={e=>{setDeviceFilter(e.target.value.trim());setOffset(0);setAuditOffset(0)}} placeholder="All devices"/></label></div>
    {windows&&<><p>{windows.total} matching windows</p>{windows.windows.map(w=><article className="audit-entry" key={w.window_uid}><strong>{w.reason} · {w.state}</strong><small>{w.effective?'Notifications suppressed':'No current suppression'} · {w.target_count} devices</small><small>{w.source_group_name??w.device_uids[0]} · {w.window_uid}</small><small>Start: {local(w.starts_at)} · End: {local(w.ends_at)}</small>{w.cancelled_at&&<small>Cancelled: {local(w.cancelled_at)}</small>}<details><summary>Target UUIDs</summary>{w.device_uids.map(uid=><small key={uid}>{uid}</small>)}</details>{summary.enabled&&(w.state==='active'||w.state==='scheduled')&&<button disabled={mutation||!!draft||!!cancel} onClick={()=>{setCancel(w);setFormError('');setNotice('')}}>Review cancellation</button>}</article>)}
    <div className="pagination"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous windows</button><button disabled={offset+limit>=windows.total} onClick={()=>setOffset(n=>n+limit)}>Next windows</button></div></>}
   </section>
   {(draft||cancel)&&<section className="panel workspace-table" aria-label="Confirm maintenance change"><h2>{draft?'Confirm maintenance window':'Confirm cancellation'}</h2>{draft?<><p>Target: {draft.device_uid??('Group '+draft.group_id+' — current membership at creation')}</p><p>Start: {draft.starts_at??'Immediately at server time'}</p><p>End: {draft.ends_at} ({local(draft.ends_at)})</p><p>Reason: {draft.reason}</p><p>Alerts may be permanently suppressed for these devices. Monitoring continues. No replay after expiry.</p></>:<p>Cancel {cancel!.reason} ({cancel!.window_uid})? Future suppression by this window ends; past suppressed alerts are not replayed.</p>}
    <div className="actions"><button disabled={mutation} onClick={()=>void mutate()}>{mutation?'Submitting...':draft?'Confirm creation':'Confirm cancellation'}</button><button disabled={mutation} onClick={()=>{setDraft(null);setCancel(null)}}>Back without changes</button></div>
   </section>}
   {audit&&<section className="panel workspace-table"><h2>Suppression history</h2><label>Event kind<select value={kind} onChange={e=>{setKind(e.target.value);setAuditOffset(0)}}><option value="">All events</option>{['device','service','port_open','port_resolved','configuration_drift'].map(k=><option key={k} value={k}>{label(k)}</option>)}</select></label><p>{audit.total} matching decisions</p>
    {audit.suppressions.map(a=><article key={a.suppression_uid} className="audit-entry"><strong>{label(a.event_kind)} · suppressed</strong><small>Device: {a.device_uid}</small><small>Window: {a.window_uid}</small><small>Event {a.event_ref}: {local(a.event_at)}</small><small>Decision: {local(a.decided_at)} · matched at {a.matched_at}</small></article>)}
    <div className="pagination"><button disabled={auditOffset===0} onClick={()=>setAuditOffset(n=>Math.max(0,n-limit))}>Previous decisions</button><button disabled={auditOffset+limit>=audit.total} onClick={()=>setAuditOffset(n=>n+limit)}>Next decisions</button></div></section>}
  </>}
  {formError&&<p role="alert" className="notice">{formError}</p>}{notice&&<p role="status">{notice}</p>}
  <p className="muted">Review open incidents after maintenance. No synthetic re-alert or replay is generated. Security events are not muted.</p>
 </section>;
}
