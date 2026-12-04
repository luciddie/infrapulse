import {useEffect,useState} from 'react';

type Delivery={status:string;attempts:number;sent_at:string|null};
type Incident={id:string;device_uid:string;collector:string;interface_name:string;kind:string;rule_enabled:boolean;status:string;reason:string;started_at:string;resolved_at:string|null;opened_value:number|null;resolved_value:number|null;recovery_reason:string|null;notifications:Record<string,Delivery>};
type Rule={id:string;device_uid:string;collector:string;expected_name:string;kind:string;enabled:boolean;last_outcome:string|null;cursor_at:string|null};
type Summary={total_incidents:number;open_incidents:number;resolved_incidents:number};
type Result={total:number;incidents:Incident[]};
const kinds:Record<string,string>={link_down:'Port down',flapping:'Port flapping',utilization:'High utilization',errors:'Error rate',discards:'Discard rate'};
const date=(v:string|null)=>v?new Date(v).toLocaleString():'—';
const label=(v:string)=>v.replaceAll('_',' ');
const limit=20;
async function get<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const r=await fetch(path,{headers:key?{'X-API-Key':key}:{},cache:'no-store',signal:AbortSignal.any([signal,AbortSignal.timeout(15000)])});
 if(!r.ok)throw Error(r.status===401?'API key required or incorrect': 'Request failed ('+r.status+')');
 return r.json() as Promise<T>;
}
export function PortIncidents({apiKey,revision}:{apiKey:string;revision:number}){
 const [status,setStatus]=useState('open');
 const [kind,setKind]=useState('');
 const [offset,setOffset]=useState(0);
 const [ruleOffset,setRuleOffset]=useState(0);
 const [retry,setRetry]=useState(0);
 const [data,setData]=useState<{summary:Summary;result:Result;rules:{total:number;rules:Rule[]}}|null>(null);
 const [busy,setBusy]=useState(true);
 const [error,setError]=useState('');
 useEffect(()=>{
  const c=new AbortController();setBusy(true);setError('');setData(null);
  const params=new URLSearchParams({limit:String(limit),offset:String(offset)});
  if(status)params.set('status',status);
  if(kind)params.set('kind',kind);
  Promise.all([
   get<Summary>('/api/port-incidents/summary',apiKey,c.signal),
   get<Result>('/api/port-incidents?'+params,apiKey,c.signal),
   get<{total:number;rules:Rule[]}>('/api/port-alert-rules?limit='+limit+'&offset='+ruleOffset,apiKey,c.signal)
  ]).then(([summary,result,rules])=>{if(!c.signal.aborted)setData({summary,result,rules})})
   .catch(e=>{if(!c.signal.aborted)setError(e.message)})
   .finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,status,kind,offset,ruleOffset,retry]);
 return <section>
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / PORT ALERTING</span><h1>Port Incidents</h1><p>Observed interface incidents and delivery history. Read-only operator view.</p></div>
  <div className="metrics">{[['Open',data?.summary.open_incidents],['Resolved',data?.summary.resolved_incidents],['Total',data?.summary.total_incidents]].map(([name,value])=><article className="metric panel" key={name}><div><strong>{value??'—'}</strong><span>{name}</span></div></article>)}</div>
  <section className="panel workspace-table"><h2>Port incident history</h2>
   <div className="inventory-tools"><label>Status<select aria-label="Filter port incident status" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0)}}><option value="open">Open</option><option value="resolved">Resolved</option><option value="">All</option></select></label>
   <label>Type<select aria-label="Filter port incident type" value={kind} onChange={e=>{setKind(e.target.value);setOffset(0)}}><option value="">All types</option>{Object.entries(kinds).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label></div>
   {busy&&<p role="status">Loading port incidents...</p>}{error&&<div><p role="alert">{error}</p><button onClick={()=>setRetry(n=>n+1)}>Retry port incidents</button></div>}
   {data&&<><p>{data.result.total} matching incidents</p>{data.result.incidents.length===0&&<p>No port incidents on this page.</p>}
    {data.result.incidents.map(i=><article key={i.id} className="audit-entry"><strong className={i.status==='open'?'red':'green'}>{kinds[i.kind]??i.kind} / {i.status}</strong><span>{i.interface_name} · {i.collector}</span><small>Device: {i.device_uid}</small><small>Observed: {date(i.started_at)}</small><span>{label(i.reason)}{i.opened_value!==null?' · '+i.opened_value.toFixed(2):''}</span>
    {i.resolved_at&&<small>Recovered: {date(i.resolved_at)} · {label(i.recovery_reason??'')}</small>}{!i.rule_enabled&&<small>Rule disabled</small>}
    {Object.entries(i.notifications).map(([event,d])=><small key={event}>Telegram {event}: {d.status} ({d.attempts} attempts){d.sent_at?' · '+date(d.sent_at):''}</small>)}
    {Object.keys(i.notifications).length===0&&<small>No notification recorded</small>}</article>)}
    <div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous incidents</button><button disabled={offset+limit>=data.result.total} onClick={()=>setOffset(n=>n+limit)}>Next incidents</button></div></>}
  </section>
  {data&&<section className="panel workspace-table"><h2>Port alert rules</h2><p>{data.rules.total} configured rules</p>{data.rules.rules.length===0&&<p>No rules on this page.</p>}
   {data.rules.rules.map(r=><article key={r.id} className="audit-entry"><strong>{r.expected_name} · {kinds[r.kind]??r.kind}</strong><small>{r.collector} · {r.device_uid}</small><span>{r.enabled?'Enabled':'Disabled'} / {r.last_outcome?label(r.last_outcome):'Not evaluated'}</span><small>Last evaluated: {date(r.cursor_at)}</small></article>)}
   <div className="actions"><button disabled={ruleOffset===0} onClick={()=>setRuleOffset(n=>Math.max(0,n-limit))}>Previous rules</button><button disabled={ruleOffset+limit>=data.rules.total} onClick={()=>setRuleOffset(n=>n+limit)}>Next rules</button></div></section>}
  <p className="muted">Missing observations do not prove an outage. Delivery status is not a guarantee of exactly-once notification.</p>
 </section>;
}
