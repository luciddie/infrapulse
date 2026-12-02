import React, {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Activity, Radar, ArrowUpRight, Check, CircleAlert, Database, LayoutDashboard, Network, Search, Server, Settings, RefreshCw, Shield, X, Laptop, Clock} from 'lucide-react';
import './style.css';

type Device={id:number;ip_address:string;hostname:string|null;vendor:string|null;mac_address:string|null;status:string;last_seen:string|null};
type Inventory={total:number;devices:Device[]};
type Page='Overview'|'Devices'|'Discovery'|'Monitoring'|'Incidents'|'History'|'Settings';
type State={inventory:Inventory;ready:boolean};
async function request<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch(path,{signal,headers:key?{'X-API-Key':key}:{},cache:'no-store'});
 if(!response.ok)throw new Error(response.status===401?'API key required or incorrect':`Request failed (${response.status})`);
 return response.json() as Promise<T>;
}
function App(){
 const [page,setPage]=useState<Page>('Overview');
 const [data,setData]=useState<State|null>(null);
 const [error,setError]=useState('');
 const [loading,setLoading]=useState(true);
 const [key,setKey]=useState('');
 const [draft,setDraft]=useState('');
 const [revision,setRevision]=useState(0);
 const [query,setQuery]=useState('');
 const [selected,setSelected]=useState<Device|null>(null);
 useEffect(()=>{const c=new AbortController();setLoading(true);setError('');setData(null);setSelected(null);
 Promise.all([request<Inventory>('/api/devices?limit=500',key,c.signal),request<{status:string}>('/ready',key,c.signal)])
 .then(([inventory,ready])=>{if(!c.signal.aborted)setData({inventory,ready:ready.status==='ready'});})
 .catch(e=>{if(!c.signal.aborted)setError(String(e.message));})
 .finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();},[key,revision]);
 const devices=data?.inventory.devices??[];
 const complete=data!==null&&data.inventory.total===devices.length;
 const online=devices.filter(d=>d.status==='online').length;
 const offline=devices.filter(d=>d.status==='offline').length;
 const filtered=devices.filter(d=>[d.hostname,d.ip_address,d.vendor,d.mac_address].some(v=>v?.toLowerCase().includes(query.toLowerCase())));
 const display=(v:number)=>data?String(v):'-';
 const open=(p:typeof page)=>{setPage(p);setSelected(null);};
 return <div className="shell"><aside><div className="brand"><div className="mark"><Activity size={26}/></div><div><strong>InfraPulse</strong><small>Infrastructure Intelligence</small></div></div><nav aria-label="Main navigation">{([{label:'Overview',Icon:LayoutDashboard},{label:'Devices',Icon:Server},{label:'Discovery',Icon:Radar},{label:'Monitoring',Icon:Activity},{label:'Incidents',Icon:CircleAlert},{label:'History',Icon:Clock},{label:'Settings',Icon:Settings}] as const).map(({label,Icon})=><button key={label} aria-current={page===label?'page':undefined} className={page===label?'active':''} onClick={()=>open(label)}><Icon size={20}/>{label}</button>)}</nav><div className="side-status"><i className={data?.ready?'dot good':'dot'}/><div><strong>{data?.ready?'API connected':loading?'Connecting...':'Not connected'}</strong><small>Local infrastructure</small></div></div></aside>
 <main><header><label className="search"><Search size={18}/><input aria-label="Search loaded devices" placeholder="Search devices, IP, vendors..." value={query} onChange={e=>{setQuery(e.target.value);setPage('Devices')}}/></label><button className="icon-btn" aria-label="Refresh data" onClick={()=>setRevision(n=>n+1)}><RefreshCw size={18}/></button><button className="avatar" aria-label="Connection settings" onClick={()=>open('Settings')}><Shield size={18}/></button></header>
 {error&&<div role="alert" className="notice"><CircleAlert size={20}/><span>{error}. Check the local API connection or enter an API key in Settings.</span><button onClick={()=>open('Settings')}>Settings</button></div>}
 {loading&&<p role="status" className="muted">Connecting to infrastructure...</p>}
 {page==='Overview'&&<><section className="hero"><span className="eyebrow">INFRASTRUCTURE / OVERVIEW</span><h1>{data?.ready?'Your infrastructure.':'Infrastructure at a glance.'}</h1><p>{data?.ready?'Connected to InfraPulse. Explore your discovered devices.':'Connect to your API to see real infrastructure data.'}</p></section>
 <div className="metrics">{[{label:'Devices',value:display(data?.inventory.total??0),Icon:Server,detail:'Discovered inventory'},{label:complete?'Online':'Online (loaded)',value:display(online),Icon:Check,detail:'Reported status',tone:'green'},{label:complete?'Offline':'Offline (loaded)',value:display(offline),Icon:CircleAlert,detail:'Reported status',tone:'red'},{label:'API status',value:data?.ready?'Ready':'-',Icon:Activity,detail:'Database readiness'}].map(({label,value,Icon,detail,tone})=><article className="metric panel" key={label}><div className={'metric-icon '+(tone??'')}><Icon size={23}/></div><div><strong>{value}</strong><span>{label}</span><small>{detail}</small></div></article>)}</div>
 <div className="overview-grid"><section className="panel canvas"><div className="panel-head"><div><h2>Network Canvas</h2><p>Discovered inventory  /  not physical topology</p></div><button onClick={()=>open('Devices')}>All devices <ArrowUpRight size={15}/></button></div><div className="orbit"><div className="ring r1"/><div className="ring r2"/><div className="ring r3"/><div className="core"><Network size={32}/><span>{display(data?.inventory.total??0)} {data?.inventory.total===1?'device':'devices'}</span></div>{devices.slice(0,8).map((d,i)=>{const a=i*2*Math.PI/Math.max(1,Math.min(devices.length,8))-Math.PI/2;return <button key={d.id} className={'node '+(d.status==='online'?'green':d.status==='offline'?'red':'')} style={{left:`${50+37*Math.cos(a)}%`,top:`${50+36*Math.sin(a)}%`}} onClick={()=>setSelected(d)} title={d.hostname??d.ip_address}><Laptop size={22}/><span>{d.hostname??d.ip_address}</span></button>})}</div><p className="canvas-note">{!data?'No live inventory loaded.':devices.length===0?'No discovered devices yet.':`Showing ${Math.min(8,devices.length)} of ${data.inventory.total} devices. Layout is illustrative.`}</p></section>
 <div className="right"><section className="panel"><div className="panel-head"><div><h2>Recently seen</h2><p>Last reported device timestamps</p></div><Clock size={18}/></div>{[...devices].sort((a,b)=>(b.last_seen??'').localeCompare(a.last_seen??'')).slice(0,4).map(d=><button className="activity-row" key={d.id} onClick={()=>setSelected(d)}><i className={'dot '+(d.status==='online'?'good':'')}/><span><strong>{d.hostname??d.ip_address}</strong><small>{d.last_seen?new Date(d.last_seen).toLocaleString():'No timestamp'}</small></span></button>)}{devices.length===0&&<p className="empty">No records to display.</p>}</section><section className="panel"><h2>Quick actions</h2><div className="actions"><button onClick={()=>open('Devices')}><Server/>Devices</button><button onClick={()=>setRevision(n=>n+1)}><RefreshCw/>Refresh</button><button onClick={()=>open('Settings')}><Settings/>Settings</button></div></section></div></div></>}
 {page==='Devices'&&<section><div className="hero"><span className="eyebrow">INFRASTRUCTURE / INVENTORY</span><h1>Devices</h1><p>{data?`${filtered.length} shown  /  ${data.inventory.total} total  /  search covers loaded devices only`:'No inventory loaded.'}</p></div><div className="device-grid">{filtered.map(d=><button className="panel device" key={d.id} onClick={()=>setSelected(d)}><Server size={26}/><strong>{d.hostname??d.ip_address}</strong><span>{d.ip_address}</span><small>{d.vendor??'Unknown vendor'}</small><span className={d.status==='online'?'green':d.status==='offline'?'red':''}>{d.status}</span></button>)}</div>{!filtered.length&&<p className="empty panel">No matching devices.</p>}</section>}
 {(['Discovery','Monitoring','Incidents','History'] as Page[]).includes(page)&&<Workspace key={page} page={page} apiKey={key} devices={devices} revision={revision}/>}
 {page==='Settings'&&<section><div className="hero"><span className="eyebrow">SYSTEM / CONNECTION</span><h1>Settings</h1><p>Local API connection</p></div><form className="panel settings" onSubmit={e=>{e.preventDefault();setKey(draft);setDraft('');setRevision(n=>n+1);}}><h2>API authentication</h2><p>Optional API key. Kept only in memory until the page is reloaded; not stored in browser storage.</p><label>API key<input type="password" autoComplete="off" value={draft} onChange={e=>setDraft(e.target.value)}/></label><div className="actions"><button type="submit">Apply key</button><button type="button" onClick={()=>{setKey('');setDraft('');setRevision(n=>n+1)}}>Clear key</button></div></form></section>}
 {selected&&<section className="inspector panel" aria-label="Device details"><div className="panel-head"><h2>Device details</h2><button aria-label="Close details" onClick={()=>setSelected(null)}><X size={19}/></button></div><Server size={32}/><h2>{selected.hostname??selected.ip_address}</h2><dl>{Object.entries({'IP address':selected.ip_address,'MAC':selected.mac_address,'Vendor':selected.vendor,'Status':selected.status,'Last seen':selected.last_seen}).map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{v??'Unknown'}</dd></React.Fragment>)}</dl></section>}
 <footer>InfraPulse  /  Obsidian workspace <span>Local workspace</span></footer></main></div>
}
type RecordRow=Record<string,unknown>;
function Workspace({page,apiKey,devices,revision}:{page:Page;apiKey:string;devices:Device[];revision:number}){
 const [rows,setRows]=useState<RecordRow[]>([]);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [network,setNetwork]=useState('');
 const [authorized,setAuthorized]=useState(false);
 const [scanId,setScanId]=useState('');
 const [scanStatus,setScanStatus]=useState<RecordRow|null>(null);
 const [submitting,setSubmitting]=useState(false);
 const [deviceId,setDeviceId]=useState('');
 const [checks,setChecks]=useState<RecordRow[]>([]);
 const [checkError,setCheckError]=useState('');
 const [checkBusy,setCheckBusy]=useState(false);
 useEffect(()=>{
  const c=new AbortController();setBusy(true);setProblem('');setRows([]);
  async function load(){
   try{
    let result:RecordRow[]=[];
    if(page==='Discovery') {const x=await request<unknown>('/api/interfaces',apiKey,c.signal); if(!Array.isArray(x))throw Error('Unexpected interface response');result=x;}
    if(page==='History')result=(await request<{scans:RecordRow[]}>('/api/scans?limit=100',apiKey,c.signal)).scans;
    if(page==='Monitoring')result=(await request<{services:RecordRow[]}>('/api/services?limit=100',apiKey,c.signal)).services;
    if(page==='Incidents'){const [a,b]=await Promise.all([request<{incidents:RecordRow[]}>('/api/incidents?limit=100',apiKey,c.signal),request<{incidents:RecordRow[]}>('/api/service-incidents?limit=100',apiKey,c.signal)]);result=[...a.incidents.map(r=>({...r,kind:'Device'})),...b.incidents.map(r=>({...r,kind:'Service'}))];}
    if(!c.signal.aborted)setRows(result);
   }catch(e){if(!c.signal.aborted)setProblem(e instanceof Error?e.message:'Request failed');}finally{if(!c.signal.aborted)setBusy(false);}
  }
  void load();return()=>c.abort();
 },[page,apiKey,revision]);
 useEffect(()=>{
  if(!scanId)return;const c=new AbortController();let timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const x=await request<RecordRow>('/api/scans/'+encodeURIComponent(scanId),apiKey,c.signal);if(c.signal.aborted)return;setScanStatus(x);if(x.status==='queued'||x.status==='pending'||x.status==='running')timer=setTimeout(poll,1500);}catch(e){if(!c.signal.aborted)setProblem(e instanceof Error?e.message:'Polling failed');}}
  void poll();return()=>{c.abort();clearTimeout(timer);};
 },[scanId,apiKey]);
 useEffect(()=>{
  const c=new AbortController();setChecks([]);setCheckError('');setCheckBusy(false);if(!deviceId)return;
  setCheckBusy(true);request<{checks:RecordRow[]}>('/api/devices/'+encodeURIComponent(deviceId)+'/health?limit=50',apiKey,c.signal).then(x=>{if(!c.signal.aborted)setChecks(x.checks)}).catch(e=>{if(!c.signal.aborted)setCheckError(e.message)}).finally(()=>{if(!c.signal.aborted)setCheckBusy(false)});return()=>c.abort();
 },[deviceId,apiKey,revision]);
 async function startScan(e:React.FormEvent){e.preventDefault();if(!authorized||submitting||scanId)return;setSubmitting(true);setProblem('');
 try{const response=await fetch('/api/scan',{method:'POST',headers:{'Content-Type':'application/json',...(apiKey?{'X-API-Key':apiKey}:{})},body:JSON.stringify({network:network.trim(),resolve_dns:false,workers:8,allow_large_scan:false})});if(!response.ok)throw Error('Scan rejected ('+response.status+')');const x=await response.json();if(typeof x.scan_id!=='string')throw Error('Invalid scan response');setScanId(x.scan_id);setAuthorized(false);}catch(e){setProblem(e instanceof Error?e.message:'Scan request failed')}finally{setSubmitting(false)}}
 const columns:Record<string,string[]>={Discovery:['name','ip','network','description'],History:['network','status','scanned_hosts','online_devices','created_at'],Monitoring:['name','device_id','protocol','port','enabled','status'],Incidents:['kind','device_id','service_id','status','reason','started_at']};
 const cell=(v:unknown)=>v===null||v===undefined?'-':typeof v==='object'?JSON.stringify(v):String(v);
 const table=(items:RecordRow[],fields:string[])=><div className="table-scroll"><table><thead><tr>{fields.map(f=><th key={f}>{f.replaceAll('_',' ')}</th>)}</tr></thead><tbody>{items.map((r,i)=><tr key={i}>{fields.map(f=><td key={f}>{cell(r[f])}</td>)}</tr>)}</tbody></table></div>;
 return <section><div className="hero"><span className="eyebrow">INFRASTRUCTURE / {page.toUpperCase()}</span><h1>{page}</h1><p>{page==='Discovery'?'Discover devices from the backend network.':page==='Monitoring'?'Service status and recorded device checks.':page==='Incidents'?'Device and service incident history.':'Recorded network scans.'}</p></div>
 {page==='Discovery'&&<form className="panel settings" onSubmit={startScan}><h2>Network discovery</h2><p>Only scan networks you are authorized to administer. Scans execute on the server, not in this browser.</p><label>IPv4 CIDR<input required placeholder="127.0.0.1/32" value={network} onChange={e=>{setNetwork(e.target.value);setAuthorized(false)}}/></label><label className="consent"><input type="checkbox" checked={authorized} onChange={e=>setAuthorized(e.target.checked)}/>I am authorized to scan this network.</label><button disabled={!authorized||submitting||!!scanId} type="submit">{submitting?'Submitting...':'Start scan'}</button>{scanId&&<div className="scan-state"><p>Scan ID: {scanId}</p><p>Status: {cell(scanStatus?.status??'waiting')}</p>{scanStatus&&<p>Scanned hosts: {cell(scanStatus.scanned_hosts??scanStatus.progress)}</p>}{['completed','failed','cancelled'].includes(String(scanStatus?.status))&&<button type="button" onClick={()=>{setScanId('');setScanStatus(null)}}>New scan</button>}</div>}</form>}
 {problem&&<p role="alert" className="notice">{problem}</p>}
 <section className="panel workspace-table"><h2>{page==='Discovery'?'Server interfaces':page==='Monitoring'?'Configured services':page==='History'?'Scan history':'Recorded incidents'}</h2><p>Loaded records: {rows.length}{page!=='Discovery'?' (up to 100 per category)':''}</p>{busy?<p role="status">Loading...</p>:problem&&rows.length===0?<p>Records unavailable.</p>:rows.length?table(rows,columns[page]):<p className="empty">No records available.</p>}</section>
 {page==='Monitoring'&&<section className="panel workspace-table"><h2>Device health history</h2><label>Device <select value={deviceId} onChange={e=>setDeviceId(e.target.value)}><option value="">Select a loaded device</option>{devices.map(d=><option key={d.id} value={d.id}>{d.hostname??d.ip_address}</option>)}</select></label>{checkError?<p role="alert">{checkError}</p>:checkBusy?<p>Loading...</p>:checks.length?table(checks,['status','latency_ms','checked_at','error']):<p className="empty">{deviceId?'No recorded checks.':'Choose a device to view recorded checks.'}</p>}</section>}</section>
}
createRoot(document.getElementById('root')!).render(<App/>);
