import {useEffect,useState} from 'react';

const sections=['memberships','domains','ports','bridges','logical_interfaces','interfaces','findings'] as const;
type Section=typeof sections[number];
type Observation={device_uid:string;ip_address:string;attempt_uid:string|null;outcome:string;error_code:string|null;attempt_overdue:boolean;observed_started_at:string|null;observed_finished_at:string|null;freshness:'fresh'|'stale'|'no_data';age_seconds:number|null};
type Summary={observation:Observation;counts:Record<Section,number>|null};
type Evidence={mode:'tagged'|'untagged'|'current_tagged'|'current_untagged';dynamic:boolean|null;disabled:boolean|null};
type Item={bridge?:string|null;interface?:string|null;name?:string;type?:string;vlan_id?:number|null;pvid?:number;bridge_cpu?:boolean;evidence?:Evidence[];disabled?:boolean|null;dynamic?:boolean|null;inactive?:boolean|null;vlan_filtering?:boolean;code?:string;severity?:string};
type Page={observation:Observation;total:number;items:Item[]};
type Devices={total:number;devices:Observation[]};
const labels:Record<Section,string>={memberships:'Membership',domains:'Bridge VLAN IDs',ports:'Bridge ports',bridges:'Bridges',logical_interfaces:'Logical VLAN interfaces',interfaces:'Interfaces',findings:'Advisory findings'};
const limit=20;
const flag=(v:boolean|null|undefined)=>v==null?'Unknown':v?'Yes':'No';
const date=(v:string|null)=>v?new Date(v).toLocaleString():'—';
const modeLabels={tagged:'T',untagged:'U',current_tagged:'CT',current_untagged:'CU'};
async function get<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch('/api/vlan-inventory'+path,{signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),headers:key?{'X-API-Key':key}:{},cache:'no-store'});
 if(!response.ok)throw Error(response.status===401||response.status===403?'VLAN inventory requires API authentication. Check Settings.':'Request failed ('+response.status+')');
 return response.json() as Promise<T>;
}
function EvidenceCell({items}:{items:Evidence[]}){
 return <>{items.map((e,i)=><span className="vlan-evidence" key={i} title={e.mode.replaceAll('_',' ')}>{modeLabels[e.mode]} <small>dynamic: {flag(e.dynamic)} · disabled: {flag(e.disabled)}</small></span>)}</>;
}
function MembershipMatrix({items}:{items:Item[]}){
 const bridges=[...new Set(items.map(x=>x.bridge??''))];
 return <>{bridges.map(b=>{
  const rows=items.filter(x=>x.bridge===b);
  const vids=[...new Set(rows.map(x=>x.vlan_id!))].sort((a,b)=>a-b);
  const ports=[...new Set(rows.map(x=>x.interface??''))].sort();
  const cells=new Map(rows.map(x=>[JSON.stringify([x.interface,x.vlan_id]),x]));
  return <div key={b} className="table-scroll"><h3>{b}</h3><table aria-label={'VLAN membership '+b}><thead><tr><th>Interface</th>{vids.map(v=><th key={v}>VLAN {v}</th>)}</tr></thead><tbody>{ports.map(p=><tr key={p}><th>{p}{rows.some(x=>x.interface===p&&x.bridge_cpu)?' (CPU)':''}</th>{vids.map(v=><td key={v}>{cells.has(JSON.stringify([p,v]))?<EvidenceCell items={cells.get(JSON.stringify([p,v]))!.evidence??[]}/>:<span className="muted">Not on page</span>}</td>)}</tr>)}</tbody></table></div>;
 })}</>;
}
function EvidenceRows({section,items}:{section:Section;items:Item[]}){
 if(section==='memberships')return <MembershipMatrix items={items}/>;
 return <>{items.map((r,i)=><article className="audit-entry" key={i}>
  <strong>{section==='findings'?r.code?.replaceAll('_',' '):r.name??r.interface??r.bridge??'Unknown'}</strong>
  {r.bridge&&<small>Bridge: {r.bridge}</small>}
  {r.interface&&<small>Interface: {r.interface}</small>}
  {r.vlan_id!=null&&<small>VLAN ID: {r.vlan_id}</small>}
  {r.pvid!=null&&<small>PVID: {r.pvid}</small>}
  {r.type&&<small>Type: {r.type}</small>}
  {'disabled' in r&&<small>Disabled: {flag(r.disabled)}</small>}
  {'dynamic' in r&&<small>Dynamic: {flag(r.dynamic)}</small>}
  {'inactive' in r&&<small>Inactive: {flag(r.inactive)}</small>}
  {'vlan_filtering' in r&&<small>VLAN filtering: {flag(r.vlan_filtering)}</small>}
  {r.severity&&<small>Severity: {r.severity}</small>}
 </article>)}</>;
}
export function VlanIntelligence({apiKey,revision}:{apiKey:string;revision:number}){
 const [devices,setDevices]=useState<Devices|null>(null);
 const [deviceOffset,setDeviceOffset]=useState(0);
 const [uid,setUid]=useState('');
 const [section,setSection]=useState<Section>('memberships');
 const [bridge,setBridge]=useState('');
 const [vid,setVid]=useState('');
 const [offset,setOffset]=useState(0);
 const [retry,setRetry]=useState(0);
 const [listError,setListError]=useState('');
 const [problem,setProblem]=useState('');
 const [busy,setBusy]=useState(false);
 const [data,setData]=useState<{summary:Summary;page:Page}|null>(null);
 useEffect(()=>{
  const controller=new AbortController();setDevices(null);setListError('');
  get<Devices>('?limit='+limit+'&offset='+deviceOffset,apiKey,controller.signal)
   .then(d=>{if(!controller.signal.aborted){setDevices(d);setUid(old=>d.devices.some(x=>x.device_uid===old)?old:d.devices[0]?.device_uid??'')}})
   .catch(e=>{if(!controller.signal.aborted){setListError(e.message);setUid('');setData(null)}});
  return()=>controller.abort();
 },[apiKey,revision,retry,deviceOffset]);
 const bridgeAllowed=['memberships','domains','ports','bridges','findings'].includes(section);
 const vidAllowed=['memberships','domains','ports','logical_interfaces','findings'].includes(section);
 const validVid=!vid||(/^\d{1,4}$/.test(vid)&&Number(vid)>=1&&Number(vid)<=4094);
 useEffect(()=>{
  const controller=new AbortController();setData(null);setProblem('');setBusy(false);
  if(!uid||!validVid)return()=>controller.abort();
  setBusy(true);
  const params=new URLSearchParams({limit:String(limit),offset:String(offset)});
  if(bridgeAllowed&&bridge.trim())params.set('bridge',bridge.trim());
  if(vidAllowed&&vid)params.set('vlan_id',vid);
  const base='/'+encodeURIComponent(uid);
  Promise.all([get<Summary>(base+'/summary',apiKey,controller.signal),get<Page>(base+'/'+section+'?'+params,apiKey,controller.signal)])
   .then(([summary,page])=>{if(controller.signal.aborted)return;
    const a=summary.observation,b=page.observation;
    if(a.attempt_uid!==b.attempt_uid||a.observed_finished_at!==b.observed_finished_at||a.freshness!==b.freshness||a.ip_address!==b.ip_address||a.outcome!==b.outcome)throw Error('Observation changed during loading. Retry to view one revision.');
    setData({summary,page});
   })
   .catch(e=>{if(!controller.signal.aborted)setProblem(e.message)})
   .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
  return()=>controller.abort();
 },[uid,section,bridge,vid,offset,apiKey,revision,retry,bridgeAllowed,vidAllowed,validVid]);
 const visible=devices?.devices.some(d=>d.device_uid===uid)?data:null;
 return <section className="vlan-workspace">
  <div className="hero"><span className="eyebrow">INFRASTRUCTURE / VLAN EVIDENCE</span><h1>VLAN Intelligence</h1><p>Read-only RouterOS inventory. Observed membership does not prove forwarding or reachability.</p></div>
  {listError?<div className="panel"><p role="alert">{listError}</p><button onClick={()=>setRetry(n=>n+1)}>Retry VLAN inventory</button></div>:!devices?<p role="status">Loading VLAN devices...</p>:devices.devices.length===0?<p className="panel">No VLAN inventory devices on this page.</p>:<div className="panel inventory-tools">
   <label>Device<select aria-label="VLAN device" value={uid} onChange={e=>{setUid(e.target.value);setOffset(0);setBridge('');setVid('')}}>{devices.devices.map(d=><option key={d.device_uid} value={d.device_uid}>{d.ip_address} · {d.device_uid}</option>)}</select></label>
   <button disabled={deviceOffset===0} onClick={()=>{setDeviceOffset(n=>Math.max(0,n-limit));setOffset(0)}}>Previous devices</button><button disabled={deviceOffset+limit>=devices.total||deviceOffset+limit>1000000} onClick={()=>{setDeviceOffset(n=>n+limit);setOffset(0)}}>Next devices</button>
  </div>}
  {devices&&uid&&<div className="panel inventory-tools">
   <label>Evidence<select aria-label="VLAN evidence section" value={section} onChange={e=>{setSection(e.target.value as Section);setOffset(0);setBridge('');setVid('')}}>{sections.map(s=><option key={s} value={s}>{labels[s]}</option>)}</select></label>
   {bridgeAllowed&&<label>Bridge<input aria-label="VLAN bridge filter" value={bridge} maxLength={255} onChange={e=>{setBridge(e.target.value);setOffset(0)}} placeholder="All bridges"/></label>}
   {vidAllowed&&<label>{section==='ports'?'PVID':'VLAN ID'}<input aria-label="VLAN ID filter" inputMode="numeric" maxLength={4} value={vid} onChange={e=>{setVid(e.target.value);setOffset(0)}} placeholder="All VLAN IDs"/></label>}
   <button onClick={()=>{setBridge('');setVid('');setOffset(0)}}>Clear VLAN filters</button>
   {!validVid&&<p role="alert">Enter a VLAN ID between 1 and 4094.</p>}
  </div>}
  {busy&&devices&&<p role="status">Loading VLAN evidence...</p>}
  {problem&&devices&&<div className="panel"><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry VLAN evidence</button></div>}
  {visible&&<>
   <div className="panel"><strong className={visible.page.observation.freshness==='fresh'?'green':'muted'}>Observation: {visible.page.observation.freshness.replaceAll('_',' ')}</strong><p>Last successful capture: {date(visible.page.observation.observed_finished_at)}</p><p>Last attempt: {visible.page.observation.outcome}{visible.page.observation.attempt_overdue?' (overdue)':''}{visible.page.observation.error_code?' · '+visible.page.observation.error_code.replaceAll('_',' '):''}</p>{visible.page.observation.freshness==='stale'&&<p role="status">Stale observation — verify before relying on these findings.</p>}</div>
   {visible.summary.counts===null?<p className="panel">No successful observation for the current device address.</p>:<>
    <div className="metrics">{(['domains','memberships','bridges','ports','findings'] as const).map(s=><article className="panel metric" key={s}><div><strong>{visible.summary.counts![s]}</strong><span>{labels[s]}</span></div></article>)}</div>
    <section className="panel workspace-table"><h2>{labels[section]}</h2><p>{visible.page.total} matching records</p>
     {section==='memberships'&&<p className="muted">T/U = configured tagged/untagged; CT/CU = current tagged/untagged. Matrix shows only this page; unlisted cells are not proof of absence.</p>}
     {section==='findings'&&<p className="muted">Advisories require review. Missing evidence can suppress findings; zero findings does not prove correct configuration.</p>}
     {visible.page.items.length===0?<p>No matching VLAN evidence.</p>:<EvidenceRows section={section} items={visible.page.items}/>}
     <div className="pagination"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous evidence</button><button disabled={offset+limit>=visible.page.total||offset+limit>1000000} onClick={()=>setOffset(n=>n+limit)}>Next evidence</button></div>
    </section>
   </>}
  </>}
 </section>;
}
