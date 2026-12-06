import {useEffect,useState} from 'react';
import {Activity,Server,Shield,CircleAlert,RefreshCw,Clock} from 'lucide-react';
import {fetchOverview,type OperationsOverview} from './api';
import './operations.css';

type Destination='Devices'|'Monitoring'|'Incidents'|'Port Incidents'|'Diagnostics'|'Settings';
const format=(n:number)=>n.toLocaleString();
const date=(s:string)=>new Date(s).toLocaleString();

function Distribution({label,total,parts}:{label:string;total:number;parts:{name:string;value:number;tone:string}[]}){
 return <div className="operations-distribution">
  {total>0?<div className="operations-bar" role="img" aria-label={label+': '+parts.map(p=>p.name+' '+p.value).join(', ')}>
   {parts.filter(p=>p.value>0).map(p=><span key={p.name} className={'operations-segment '+p.tone} style={{flexGrow:p.value}}/>)}
  </div>:<p>No records available.</p>}
  <dl>{parts.map(p=><div key={p.name}><dt><i className={'operations-dot '+p.tone}/>{p.name}</dt><dd>{format(p.value)}</dd></div>)}</dl>
 </div>;
}

export function OperationsPage({apiKey,revision,onNavigate}:{apiKey:string;revision:number;onNavigate:(page:Destination)=>void}){
 const [retry,setRetry]=useState(0);
 const [result,setResult]=useState<{key:string;revision:number;retry:number;data:OperationsOverview|null;error:string}|null>(null);
 useEffect(()=>{
  if(!apiKey.trim()){setResult(null);return;}
  const c=new AbortController();
  fetchOverview(apiKey,c.signal).then(data=>{if(!c.signal.aborted)setResult({key:apiKey,revision,retry,data,error:''});})
   .catch(e=>{if(!c.signal.aborted)setResult({key:apiKey,revision,retry,data:null,error:e instanceof Error?e.message:'Operations overview unavailable.'});});
  return()=>c.abort();
 },[apiKey,revision,retry]);
 const current=result?.key===apiKey&&result.revision===revision&&result.retry===retry?result:null;
 const data=current?.data;
 return <section className="operations-page" aria-label="Network operations">
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / OPERATIONS</span>
   <h1>Network Operations</h1><p>Recorded infrastructure state, incident counts and recent diagnostic activity.</p>
  </div>
  <div className="panel operations-toolbar"><div><h2>Operations overview</h2>
   <p>{data?'Snapshot collected: '+date(data.observed_at):'No overview snapshot available.'}</p>
   <p>Recorded state, not live reachability or historical uptime. No active probes are performed.</p></div>
   <button disabled={!apiKey.trim()||!current} onClick={()=>setRetry(n=>n+1)}><RefreshCw size={16}/>Refresh overview</button>
  </div>
  {!apiKey.trim()?<div className="panel"><p role="alert">Enter an API key in Settings to use Operations.</p><button onClick={()=>onNavigate('Settings')}>Connection settings</button></div>:
   !current?<p role="status">Loading operations overview...</p>:
   current.error?<div className="panel"><p role="alert">{current.error}</p><button onClick={()=>setRetry(n=>n+1)}>Retry overview</button></div>:null}
  {data&&<>
   <div className="metrics operations-metrics">
    {[{label:'Inventory devices',value:data.devices.total,Icon:Server,tone:''},
     {label:'Recorded online',value:data.devices.online,Icon:Activity,tone:'green'},
     {label:'Recorded offline',value:data.devices.offline,Icon:CircleAlert,tone:'red'},
     {label:'Open incident records',value:data.open_incidents.device+data.open_incidents.service+data.open_incidents.port,Icon:Shield,tone:''}].map(({label,value,Icon,tone})=>
      <article className="panel metric" key={label}><div className={'metric-icon '+tone}><Icon size={22}/></div><div><strong>{format(value)}</strong><span>{label}</span></div></article>)}
   </div>
   <div className="operations-grid">
    <article className="panel operations-card"><div className="panel-head"><h2>Device status</h2><button onClick={()=>onNavigate('Devices')}>View devices</button></div>
     <p>Inventory status across all devices, including unknown states.</p>
     <Distribution label="Recorded device status" total={data.devices.total} parts={[
      {name:'Online',value:data.devices.online,tone:'good'},{name:'Offline',value:data.devices.offline,tone:'bad'},{name:'Unknown',value:data.devices.unknown,tone:'neutral'}]}/>
    </article>
    <article className="panel operations-card"><div className="panel-head"><h2>Service status</h2><button onClick={()=>onNavigate('Monitoring')}>View monitoring</button></div>
     <p>{format(data.services.enabled)} enabled / {format(data.services.disabled)} disabled. Last recorded status, not a live check.</p>
     <Distribution label="Enabled service status" total={data.services.enabled} parts={[
      {name:'Recorded healthy',value:data.services.recorded_healthy,tone:'good'},{name:'Recorded failed',value:data.services.recorded_failed,tone:'bad'},{name:'Unknown',value:data.services.unknown,tone:'neutral'}]}/>
    </article>
   </div>
   <div className="operations-grid">
    <article className="panel operations-card" aria-label="Incident overview">
     <h2>Incident overview</h2>
     <p>Open incident records by category. Records may overlap and do not establish current impact.</p>
     <div className="operations-incident-list">
      <button onClick={()=>onNavigate('Incidents')}><span>Device incidents</span><strong>{format(data.open_incidents.device)}</strong></button>
      <button onClick={()=>onNavigate('Incidents')}><span>Service incidents</span><strong>{format(data.open_incidents.service)}</strong></button>
      <button onClick={()=>onNavigate('Port Incidents')}><span>Port incidents</span><strong>{format(data.open_incidents.port)}</strong></button>
     </div>
    </article>
    <article className="panel operations-card" aria-label="Diagnostic activity">
     <div className="panel-head"><h2>Recent diagnostic activity</h2><button onClick={()=>onNavigate('Diagnostics')}>Open diagnostics</button></div>
     <p>Latest saved snapshots only. Unsaved probes and historical payloads are not included.</p>
     {!data.recent_snapshots.length&&<p>No saved diagnostic snapshots.</p>}
     {data.recent_snapshots.length>0&&<div className="operations-snapshots">{data.recent_snapshots.map(x=>
      <div key={x.run_uid} className="operations-snapshot">
       <Clock size={17}/><div><strong>{x.kind}</strong><p>Saved: {date(x.created_at)}</p><p>Device UUID: {x.device_uid}</p>
        <details><summary>Snapshot metadata</summary><p>Run UUID: {x.run_uid}</p><p>Observed: {date(x.observed_at)}</p><p>Schema version: {x.schema_version}</p></details></div>
      </div>)}</div>}
     {data.recent_snapshots_truncated&&<p>Showing only the latest 20 saved snapshots.</p>}
    </article>
   </div>
  </>}
 </section>;
}
