import {useEffect,useRef,useState} from 'react';
import {fetchPassive,fetchCorrelation,saveSnapshot,validUid,DiagnosticError} from './api';
import {PassiveEvidence} from './PassiveEvidence';
import {ActiveProbes} from './ActiveProbes';
import {IncidentCorrelation} from './IncidentCorrelation';
import {DiagnosticHistory} from './DiagnosticHistory';
import {TopologyDiagnosticsPanel} from './TopologyDiagnosticsPanel';
import type {DeviceOption,Passive,Correlation} from './types';
import './diagnostics.css';

function DeviceDiagnostics({uid,apiKey,revision}:{uid:string;apiKey:string;revision:number}){
 const [passive,setPassive]=useState<Passive|null>(null);
 const [correlation,setCorrelation]=useState<Correlation|null>(null);
 const [errors,setErrors]=useState({passive:'',correlation:''});
 const [refresh,setRefresh]=useState(0);
 const [historyRevision,setHistoryRevision]=useState(0);
 const [saveMessage,setSaveMessage]=useState('');
 const [saving,setSaving]=useState(false);
 const [uncertain,setUncertain]=useState(false);
 const pending=useRef<AbortController|null>(null);
 useEffect(()=>()=>{pending.current?.abort();},[]);
 useEffect(()=>{
  const c=new AbortController();setPassive(null);setCorrelation(null);setErrors({passive:'',correlation:''});
  fetchPassive(uid,apiKey,c.signal).then(x=>{if(!c.signal.aborted)setPassive(x);}).catch(e=>{if(!c.signal.aborted)setErrors(old=>({...old,passive:e.message}));});
  fetchCorrelation(uid,apiKey,c.signal).then(x=>{if(!c.signal.aborted)setCorrelation(x);}).catch(e=>{if(!c.signal.aborted)setErrors(old=>({...old,correlation:e.message}));});
  return()=>c.abort();
 },[uid,apiKey,revision,refresh]);
 async function save(kind:'passive'|'correlation'){
  if(pending.current||uncertain)return;
  const c=new AbortController();pending.current=c;setSaving(true);setSaveMessage('');
  try{const x=await saveSnapshot(uid,apiKey,c.signal,kind);if(!c.signal.aborted){setSaveMessage('Snapshot saved: '+x.run_uid);setHistoryRevision(n=>n+1);}}
  catch(e){if(!c.signal.aborted){setSaveMessage(e instanceof Error?e.message:'Save failed');setUncertain(e instanceof DiagnosticError&&e.uncertain);}}
  finally{if(pending.current===c)pending.current=null;if(!c.signal.aborted)setSaving(false);}
 }
 return <div className="diagnostic-stack">
  <div className="panel diagnostic-stack">
   <h2>Diagnostic actions</h2><p>Read requests do not create history entries. Saving collects a new snapshot, not the displayed result.</p>
   <div className="actions"><button onClick={()=>setRefresh(n=>n+1)}>Refresh evidence</button><button disabled={saving||uncertain||!passive} onClick={()=>void save('passive')}>Save passive snapshot</button><button disabled={saving||uncertain||!correlation} onClick={()=>void save('correlation')}>Save correlation snapshot</button></div>
   {saveMessage&&<p role="status">{saveMessage}</p>}
   {uncertain&&<button onClick={()=>{setUncertain(false);setSaveMessage('');}}>Acknowledge uncertain save outcome</button>}
  </div>
  {errors.passive?<p role="alert">{errors.passive}</p>:!passive?<p role="status">Loading passive evidence...</p>:null}
  {passive&&<PassiveEvidence data={passive}/>}
  {passive&&<ActiveProbes data={passive} apiKey={apiKey} onSaved={()=>setHistoryRevision(n=>n+1)}/>}
  {errors.correlation?<p role="alert">{errors.correlation}</p>:!correlation?<p role="status">Loading correlation...</p>:null}
  {correlation&&<IncidentCorrelation data={correlation}/>}
  <DiagnosticHistory uid={uid} apiKey={apiKey} revision={historyRevision+revision}/>
 </div>;
}
export function DiagnosticsPage({devices,apiKey,revision,initialUid='',authenticated=false}:{devices:DeviceOption[];apiKey:string;revision:number;initialUid?:string;authenticated?:boolean}){
 const [uid,setUid]=useState(initialUid);
 const eligible=devices.filter(d=>d.device_uid&&validUid(d.device_uid));
 const canAccess=authenticated||Boolean(apiKey.trim());
 return <section className="diagnostic-stack">
  <div className="hero"><span className="eyebrow">OPERATIONS / DIAGNOSTICS</span><h1>Diagnostics</h1><p>Recorded evidence, explicit active probes, incident hypotheses and saved snapshots.</p></div>
  <div className="panel diagnostic-device-bar"><label>Diagnostic device<select aria-label="Diagnostic device" value={uid} onChange={e=>setUid(e.target.value)}>
   <option value="">Select a device</option>{eligible.map(d=><option key={d.device_uid} value={d.device_uid}>{d.display_name||d.hostname||d.ip_address} / {d.ip_address}</option>)}
  </select></label><p>Selection is limited to loaded inventory devices with a valid UUID.</p>
  {!canAccess&&<p role="alert">Enter an API key in Settings to use diagnostics.</p>}</div>
  {canAccess&&eligible.some(d=>d.device_uid===uid)&&<DeviceDiagnostics key={uid+':'+revision} uid={uid} apiKey={apiKey} revision={revision}/>}
  <TopologyDiagnosticsPanel apiKey={apiKey} revision={revision} deviceUid={eligible.some(d=>d.device_uid===uid)?uid:undefined}/>
 </section>;
}
