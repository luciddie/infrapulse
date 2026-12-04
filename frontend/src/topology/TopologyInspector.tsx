import {useEffect, useState} from 'react';
import {PortDashboard} from './PortDashboard';
import {fetchInterfacePage, PAGE_SIZE} from './api';
import type {InterfacePage, TopologyLink} from './types';
import type {LayoutNode} from './layout';

export type TopologySelection =
  | {kind:'node'; node:LayoutNode}
  | {kind:'link'; link:TopologyLink};

function Fields({rows}:{rows:[string,string|number|null|undefined][]}) {
  return <dl className="topology-fields">{rows.map(([label,value])=>
    <div key={label}><dt>{label}</dt><dd>{value ?? 'Unknown'}</dd></div>)}</dl>;
}

function InterfaceList({deviceId,apiKey,revision}:{
  deviceId:number; apiKey:string; revision:number;
}) {
  const [offset,setOffset]=useState(0);
  const [selectedPort,setSelectedPort]=useState<number|null>(null);
  const [retry,setRetry]=useState(0);
  const [result,setResult]=useState<{offset:number; key:string; revision:number; retry:number; data:InterfacePage|null; error:string}|null>(null);
  useEffect(()=>{
    const controller=new AbortController();
    fetchInterfacePage(deviceId,apiKey,controller.signal,offset).then(data=>{
      if(!controller.signal.aborted)setResult({offset,key:apiKey,revision,retry,data,error:''});
    }).catch(error=>{
      if(!controller.signal.aborted)setResult({offset,key:apiKey,revision,retry,data:null,error:error instanceof Error?error.message:'Interface request failed'});
    });
    return ()=>controller.abort();
  },[deviceId,apiKey,offset,revision,retry]);
  const current=result?.offset===offset && result.key===apiKey && result.revision===revision && result.retry===retry?result:null;
  const data=current?.data;
  return <section className="topology-interface-list" aria-label="Device interfaces">
    <h3>Interfaces</h3>
    {!current?<p role="status">Loading interfaces…</p>:current.error?
      <div role="alert"><p>{current.error}</p><button onClick={()=>setRetry(n=>n+1)}>Retry</button></div>:null}
    {data && <>
      <p>{data.total} recorded interfaces. Status reflects the last observation.</p>
      {!data.interfaces.length && <p>No interfaces on this page.</p>}
      {data.interfaces.map(port=><details key={port.id}>
        <summary>{port.name} · {port.oper_status} · {port.collector}</summary>
        <Fields rows={[
          ['MAC address',port.mac_address],['Administrative state',port.admin_status],
          ['Operational state',port.oper_status],['Speed',port.speed_bps===null?null:port.speed_bps.toLocaleString()+' bps'],
          ['Collector',port.collector],['Interface key',port.interface_key],['Description',port.description],
          ['First seen',port.first_seen],['Last seen',port.last_seen],
        ]}/>
        <button aria-expanded={selectedPort===port.id} onClick={()=>setSelectedPort(id=>id===port.id?null:port.id)}>{selectedPort===port.id?'Hide port monitoring':'View port monitoring'}</button>
        {selectedPort===port.id&&<PortDashboard key={port.id} interfaceId={port.id} apiKey={apiKey} revision={revision}/>}
      </details>)}
      <div className="topology-controls">
        <button disabled={offset===0} onClick={()=>{setSelectedPort(null);setOffset(n=>Math.max(0,n-PAGE_SIZE));}}>Previous interfaces</button>
        <span>Page {Math.floor(offset/PAGE_SIZE)+1}</span>
        <button disabled={offset+PAGE_SIZE>=data.total} onClick={()=>{setSelectedPort(null);setOffset(n=>n+PAGE_SIZE);}}>Next interfaces</button>
      </div>
    </>}
    {!data && offset>0 && <button onClick={()=>setOffset(0)}>First page</button>}
  </section>;
}

export function TopologyInspector({selection,apiKey,revision,onClose}:{
  selection:TopologySelection|null; apiKey:string; revision:number; onClose:()=>void;
}) {
  if(!selection)return <section className="topology-inspector panel"><h2>Topology details</h2><p>Select a device or link to inspect its recorded evidence.</p></section>;
  const node=selection.kind==='node'?selection.node:null;
  const link=selection.kind==='link'?selection.link:null;
  return <section className="topology-inspector panel" aria-label="Topology details">
    <div className="panel-head"><h2>{node?'Device details':'Link evidence'}</h2><button onClick={onClose} aria-label="Close topology details">×</button></div>
    {node && <>
      <h3>{node.label}</h3>
      {node.device ? <>
        <Fields rows={[
          ['IP address',node.device.ip_address],['Hostname',node.device.hostname],
          ['Display name',node.device.display_name],['Inventory status',node.device.status],
          ['Device UID',node.device.device_uid],
        ]}/>
        <InterfaceList key={node.device.device_uid} deviceId={node.device.id} apiKey={apiKey} revision={revision}/>
      </>:<p>No verified inventory record for this node. Interface requests are not available.</p>}
    </>}
    {link && <>
      <Fields rows={[
        ['Status',link.status],['Protocol / source',link.protocol],
        ['Source device ID',link.source_device_id],['Source interface',link.source_interface],
        ['Target device ID',link.target_device_id],['Target interface',link.target_interface],
        ['Advertised chassis',link.remote_chassis_id],['Advertised port',link.remote_port_id],
        ['Evidence IDs',link.evidence_ids.join(', ')],['Expires at',link.expires_at],
      ]}/>
      <p>{link.status==='corroborated'?'Reciprocal observations corroborate this link.':'This observation does not establish a confirmed physical connection.'}</p>
    </>}
  </section>;
}
