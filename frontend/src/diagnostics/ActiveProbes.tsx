import {useEffect,useRef,useState} from 'react';
import {DiagnosticError,runProbe,saveActiveSnapshot} from './api';
import type {Passive,Probe,HistoryEntry} from './types';

export function ActiveProbes({data,apiKey,onSaved}:{data:Passive;apiKey:string;onSaved:()=>void}) {
 const [service,setService]=useState('');
 const [confirmed,setConfirmed]=useState(false);
 const [persist,setPersist]=useState(false);
 const [busy,setBusy]=useState(false);
 const [uncertain,setUncertain]=useState(false);
 const [error,setError]=useState('');
 const [result,setResult]=useState<Probe|null>(null);
 const [saved,setSaved]=useState<HistoryEntry|null>(null);
 const pending=useRef<AbortController|null>(null);
 useEffect(()=>()=>{pending.current?.abort();},[]);
 const services=data.services.filter(s=>s.enabled&&s.protocol==='tcp');
 const eligible=service===''||services.some(s=>String(s.service_id)===service);
 async function submit(){
  if(!confirmed||!eligible||!apiKey.trim()||pending.current||uncertain)return;
  const controller=new AbortController();pending.current=controller;
  setBusy(true);setConfirmed(false);setError('');setResult(null);setSaved(null);
  try{
   const id=service===''?null:Number(service);
   if(persist){
    const entry=await saveActiveSnapshot(data.device_uid,apiKey,controller.signal,id);
    if(!controller.signal.aborted){setSaved(entry);onSaved();}
   }else{
    const response=await runProbe(data.device_uid,apiKey,controller.signal,id);
    if(!controller.signal.aborted)setResult(response);
   }
  }catch(e){
   if(!controller.signal.aborted){
    setError(e instanceof Error?e.message:'Diagnostic request failed');
    setUncertain(e instanceof DiagnosticError&&e.uncertain);
   }
  }finally{
   if(pending.current===controller)pending.current=null;
   if(!controller.signal.aborted)setBusy(false);
  }
 }
 return <section className="panel diagnostic-stack" aria-label="Active probes">
  <h2>Active probes</h2>
  <p>Run a single authorized network check against the selected inventory device. Server policy and rate limits apply. HTTP probes are unavailable.</p>
  <p>Inventory target at snapshot time: {data.current_ip}. The server resolves the current target.</p>
  <label>Probe target<select aria-label="Probe target" value={service} disabled={busy||uncertain} onChange={e=>{setService(e.target.value);setConfirmed(false);setResult(null);setSaved(null);}}>
   <option value="">ICMP / device reachability</option>
   {services.map(s=><option key={s.service_id} value={s.service_id}>TCP / service #{s.service_id}</option>)}
  </select></label>
  {data.services_truncated&&<p>Service selection is limited to the recorded evidence subset.</p>}
  {!eligible&&<p role="alert">Selected service is no longer available. Select another target.</p>}
  <label><input type="checkbox" checked={persist} disabled={busy||uncertain} onChange={e=>{setPersist(e.target.checked);setConfirmed(false);}}/> Save this new probe as a diagnostic snapshot</label>
  <label><input type="checkbox" checked={confirmed} disabled={busy||uncertain} onChange={e=>setConfirmed(e.target.checked)}/> I authorize this single active network probe</label>
  <button disabled={!confirmed||busy||uncertain||!eligible||!apiKey.trim()} onClick={()=>void submit()}>{busy?'Probe in progress...':'Run active probe'}</button>
  {busy&&<p role="status">Waiting for the server. Do not retry while the request is pending.</p>}
  {error&&<p role="alert">{error}</p>}
  {uncertain&&<div><p>Verify the previous outcome before allowing another probe. Unsaved probes may not appear in history.</p><button onClick={()=>{setUncertain(false);setConfirmed(false);setError('');}}>Acknowledge uncertain outcome</button></div>}
  {result&&<div aria-label="Probe result"><h3>Probe result</h3><dl className="diagnostic-fields">
   <dt>Protocol</dt><dd>{result.protocol}</dd><dt>Target IP</dt><dd>{result.ip_address}</dd>
   <dt>Status</dt><dd>{result.status}</dd><dt>Service</dt><dd>{result.service_id??'Device'}</dd>
   <dt>Latency</dt><dd>{result.latency_ms===null?'Unknown':result.latency_ms+' ms'}</dd>
   <dt>Observed</dt><dd>{result.observed_at}</dd></dl><p>Point-in-time result; not a confirmed root cause.</p></div>}
  {saved&&<div aria-label="Saved probe result"><h3>Probe snapshot saved</h3><p>Run UUID: {saved.run_uid}</p><p>Observed: {saved.observed_at}</p><pre className="diagnostic-json">{JSON.stringify(saved.result,null,2)}</pre></div>}
 </section>;
}
