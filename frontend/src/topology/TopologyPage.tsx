import {useEffect,useMemo,useState} from 'react';
import {fetchTopologyPage,PAGE_SIZE} from './api';
import {layoutGraph} from './layout';
import {TopologyCanvas} from './TopologyCanvas';
import {ConnectionMap} from './ConnectionMap';
import type {MapDevice} from './ConnectionMap';
import {LayeredTopologyPanel} from './LayeredTopologyPanel';
import {TopologyInspector} from './TopologyInspector';
import type {TopologySelection} from './TopologyInspector';
import type {TopologyPageData} from './types';

export function TopologyPage({apiKey,revision,devices=[]}:{apiKey:string;revision:number;devices?:MapDevice[]}){
  const [viewMode,setViewMode]=useState<'evidence'|'map'|'layered'>('evidence');
  const [offset,setOffset]=useState(0);
  const [stale,setStale]=useState(true);
  const [refresh,setRefresh]=useState(0);
  const [query,setQuery]=useState('');
  const [protocol,setProtocol]=useState('all');
  const [status,setStatus]=useState('all');
  const [selection,setSelection]=useState<TopologySelection|null>(null);
  const [result,setResult]=useState<{key:string;revision:number;refresh:number;offset:number;stale:boolean;data:TopologyPageData|null;error:string}|null>(null);
  useEffect(()=>{
    const c=new AbortController();
    fetchTopologyPage(apiKey,c.signal,offset,stale).then(data=>{
      if(!c.signal.aborted)setResult({key:apiKey,revision,refresh,offset,stale,data,error:''});
    }).catch(e=>{
      if(!c.signal.aborted)setResult({key:apiKey,revision,refresh,offset,stale,data:null,error:e instanceof Error?e.message:'Topology request failed'});
    });
    return()=>c.abort();
  },[apiKey,revision,refresh,offset,stale]);
  const current=result && result.key===apiKey && result.revision===revision && result.refresh===refresh && result.offset===offset && result.stale===stale?result:null;
  const data=current?.data;
  const graph=useMemo(()=>{
    if(!data)return layoutGraph([],[]);
    const nodes=new Map(data.nodes.map(n=>[n.id,n]));
    const needle=query.trim().toLowerCase();
    const links=data.links.filter(l=>{
      if(protocol!=='all'&&l.protocol!==protocol)return false;
      if(status!=='all'&&l.status!==status)return false;
      if(!needle)return true;
      const a=nodes.get(l.source_device_id), b=l.target_device_id===null?undefined:nodes.get(l.target_device_id);
      return [a?.ip_address,a?.hostname,a?.display_name,b?.ip_address,b?.hostname,b?.display_name,l.remote_chassis_id,l.remote_port_id,l.source_interface,l.target_interface].some(v=>v?.toLowerCase().includes(needle));
    });
    const ids=new Set<number>();
    for(const l of links){ids.add(l.source_device_id);if(l.target_device_id!==null)ids.add(l.target_device_id);}
    return layoutGraph(data.nodes.filter(n=>ids.has(n.id)),links);
  },[data,query,protocol,status]);
  // Derive selection from current evidence, never keep an old record visible
  // after a page, credential or filter change.
  let visibleSelection:TopologySelection|null=null;
  if(selection?.kind==='node'){
    const node=graph.nodes.find(n=>n.key===selection.node.key);
    if(node)visibleSelection={kind:'node',node};
  }else if(selection?.kind==='link'){
    const edge=graph.edges.find(e=>e.link.id===selection.link.id);
    if(edge)visibleSelection={kind:'link',link:edge.link};
  }
  function changePage(next:number){setSelection(null);setOffset(next);}
  function reset(){setQuery('');setProtocol('all');setStatus('all');setSelection(null);}
  return <section>
    <div className="hero"><span className="eyebrow">INFRASTRUCTURE / TOPOLOGY</span><h1>Topology</h1><p>Recorded network evidence and interactive SprutHub-style connection map.</p></div>
    <div className="operator-tabs topology-tabs">
      <button type="button" className={viewMode==='evidence'?'active':''} onClick={()=>setViewMode('evidence')}>Evidence Graph</button>
      <button type="button" className={viewMode==='map'?'active':''} onClick={()=>setViewMode('map')}>Connection Map (Mesh View)</button>
      <button type="button" className={viewMode==='layered'?'active':''} onClick={()=>setViewMode('layered')}>Advanced Topology</button>
    </div>
    {viewMode==='layered'?<LayeredTopologyPanel apiKey={apiKey} revision={revision+refresh}/>:viewMode==='map'?<section className="panel"><ConnectionMap devices={devices} apiKey={apiKey} revision={revision+refresh}/></section>:<>
    <div className="panel inventory-tools topology-filters">
      <label>Search this page<input aria-label="Search topology" maxLength={255} value={query} onChange={e=>{setQuery(e.target.value);setSelection(null);}} placeholder="Device, IP, interface…"/></label>
      <label>Protocol<select aria-label="Topology protocol" value={protocol} onChange={e=>{setProtocol(e.target.value);setSelection(null);}}>
        <option value="all">All protocols</option>{[...new Set(['lldp','routeros',...(data?.links.map(l=>l.protocol)??[])])].sort().map(p=><option key={p} value={p}>{p}</option>)}
      </select></label>
      <label>Evidence status<select aria-label="Topology evidence status" value={status} onChange={e=>{setStatus(e.target.value);setSelection(null);}}>
        <option value="all">All statuses</option>{['corroborated','one_sided','unresolved','stale'].map(s=><option key={s} value={s}>{s.replace('_',' ')}</option>)}
      </select></label>
      <label className="topology-checkbox"><input type="checkbox" checked={stale} onChange={e=>{setStale(e.target.checked);changePage(0);}}/>Include stale evidence</label>
      <button onClick={reset}>Reset filters</button><button onClick={()=>{setSelection(null);setRefresh(n=>n+1);}}>Refresh topology</button>
    </div>
    {!current?<p role="status">Loading topology…</p>:current.error?<p role="alert" className="notice">{current.error}</p>:null}
    {data&&<>
      <p className="topology-summary" aria-live="polite">{graph.edges.length} matching links on this page · {data.total} total links · Snapshot {new Date(data.observed_at).toLocaleString()}</p>
      <div className="topology-workspace">
        <TopologyCanvas key={offset+':'+stale+':'+revision+':'+refresh} graph={graph} selected={visibleSelection?.kind==='node'?visibleSelection.node.key:null}
          onNode={node=>setSelection({kind:'node',node})} onLink={link=>setSelection({kind:'link',link})}/>
        <TopologyInspector selection={visibleSelection} apiKey={apiKey} revision={revision+refresh} onClose={()=>setSelection(null)}/>
      </div>
      <div className="panel pagination"><span>Page {Math.floor(offset/PAGE_SIZE)+1} of {Math.max(1,Math.ceil(data.total/PAGE_SIZE))}. Filters apply to the loaded page.</span>
        <div className="actions"><button disabled={offset===0} onClick={()=>changePage(Math.max(0,offset-PAGE_SIZE))}>Previous topology page</button>
        <button disabled={offset+PAGE_SIZE>=data.total} onClick={()=>changePage(offset+PAGE_SIZE)}>Next topology page</button></div>
      </div>
    </>}
    {!data&&offset>0&&<button onClick={()=>changePage(0)}>First topology page</button>}
    </>}
  </section>;
}
