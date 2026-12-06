import {useEffect,useState} from 'react';
import {fetchHistory,fetchHistoryEntry} from './api';
import type {Kind,HistoryPage,HistoryEntry} from './types';

export function DiagnosticHistory({uid,apiKey,revision}:{uid:string;apiKey:string;revision:number}){
 const [kind,setKind]=useState<Kind|''>('');
 const [cursor,setCursor]=useState<string[]>([]);
 const [page,setPage]=useState<HistoryPage|null>(null);
 const [selected,setSelected]=useState('');
 const [entry,setEntry]=useState<HistoryEntry|null>(null);
 const [error,setError]=useState('');
 const [detailError,setDetailError]=useState('');
 const [retry,setRetry]=useState(0);
 useEffect(()=>{
  const c=new AbortController();setPage(null);setError('');setSelected('');setEntry(null);
  fetchHistory(uid,apiKey,c.signal,kind||undefined,cursor.at(-1)).then(x=>{if(!c.signal.aborted)setPage(x);}).catch(e=>{if(!c.signal.aborted)setError(e.message);});
  return()=>c.abort();
 },[uid,apiKey,kind,cursor,revision,retry]);
 useEffect(()=>{
  const c=new AbortController();setEntry(null);setDetailError('');
  if(selected)fetchHistoryEntry(uid,selected,apiKey,c.signal).then(x=>{if(!c.signal.aborted)setEntry(x);}).catch(e=>{if(!c.signal.aborted)setDetailError(e.message);});
  return()=>c.abort();
 },[uid,apiKey,selected,revision,retry]);
 return <section className="panel diagnostic-stack" aria-label="Diagnostic history">
  <h2>Diagnostic history</h2><p>Saved point-in-time snapshots, not current device state.</p>
  <div className="actions"><label>Snapshot kind<select aria-label="Snapshot kind" value={kind} onChange={e=>{setKind(e.target.value as Kind|'');setCursor([]);setPage(null);setSelected('');setEntry(null);}}>
   <option value="">All kinds</option><option value="passive">Passive</option><option value="active">Active</option><option value="correlation">Correlation</option>
  </select></label><button onClick={()=>{setCursor([]);setRetry(n=>n+1);}}>Refresh history</button></div>
  {error?<p role="alert">{error}</p>:!page?<p role="status">Loading history...</p>:null}
  {page&&<>{!page.entries.length&&<p>No saved snapshots on this page.</p>}
   {page.entries.map(x=><div key={x.run_uid}><button aria-expanded={selected===x.run_uid} onClick={()=>{setEntry(null);setSelected(old=>old===x.run_uid?'':x.run_uid);}}>{x.kind} / {x.created_at}</button><p>Observed: {x.observed_at} / Schema {x.schema_version}</p></div>)}
   <div className="actions"><button disabled={!cursor.length} onClick={()=>{setPage(null);setSelected('');setEntry(null);setCursor(c=>c.slice(0,-1));}}>Previous snapshots</button><span>Page {cursor.length+1}</span><button disabled={!page.has_more||!page.entries.length} onClick={()=>{const last=page.entries.at(-1);if(last){setPage(null);setSelected('');setEntry(null);setCursor(c=>[...c,last.run_uid]);}}}>Next snapshots</button></div>
  </>}
  {selected&&<section aria-label="Snapshot details"><h3>Snapshot details</h3>{detailError?<p role="alert">{detailError}</p>:!entry?<p role="status">Loading snapshot...</p>:<><p>Run UUID: {entry.run_uid}</p><p>Schema version: {entry.schema_version}</p><pre className="diagnostic-json">{JSON.stringify(entry.result,null,2)}</pre></>}</section>}
 </section>;
}
