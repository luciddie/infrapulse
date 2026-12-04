import {useEffect,useState} from 'react';
import {fetchPortHistory,fetchPortEvents} from './api';
import type {PortHistory,PortEvents,PortSample} from './types';

const format=(value:number|null|undefined,unit:string,scale=1)=>
  value==null||!Number.isFinite(value)?'Unknown':(value/scale).toLocaleString(undefined,{maximumFractionDigits:2})+' '+unit;

function TrafficChart({samples}:{samples:PortSample[]}){
  const rows=[...samples].reverse();
  const times=rows.map(s=>Date.parse(s.collected_at));
  const first=times[0],last=times[times.length-1];
  const max=Math.max(1,...rows.flatMap(s=>[s.rates.rx_bps??0,s.rates.tx_bps??0]));
  const series=(key:'rx_bps'|'tx_bps')=>{
    let path='',connected=false;
    const points:{x:number;y:number}[]=[];
    rows.forEach((s,i)=>{
      const value=s.rates[key];
      if(value===null||!Number.isFinite(value)||!Number.isFinite(times[i])){connected=false;return;}
      const x=12+(last>first?(times[i]-first)/(last-first):0.5)*276;
      const y=100-value/max*86;
      if(i>0&&times[i]-times[i-1]>900000)connected=false;
      path+=(connected?' L':' M')+x+' '+y;
      points.push({x,y});connected=true;
    });
    return {path,points};
  };
  if(!rows.some(s=>s.rates.rx_bps!==null||s.rates.tx_bps!==null))return <p>No calculable traffic intervals on this page.</p>;
  return <figure className="port-chart">
    <figcaption>RX / TX traffic · {format(max,'Mbps',1e6)} scale</figcaption>
    <svg viewBox="0 0 300 116" role="img" aria-label="Recorded RX and TX traffic rates">
      {[14,43,71,100].map(y=><path key={y} d={'M12 '+y+' H288'} stroke="#ffffff22" strokeDasharray="3 4"/>)}
      {(['rx_bps','tx_bps'] as const).map((key,i)=>{
        const {path,points}=series(key);const color=i?'#a5b4fc':'#8dd47e';
        return <g key={key}><path d={path} fill="none" stroke={color} strokeWidth={2}/>{points.map((p,j)=><circle key={j} cx={p.x} cy={p.y} r={2} fill={color}/>)}</g>;
      })}
    </svg>
    <div className="port-legend"><span>RX</span><span>TX</span></div>
    <small>{new Date(first).toLocaleString()} — {new Date(last).toLocaleString()}</small>
  </figure>;
}

export function PortDashboard({interfaceId,apiKey,revision}:{interfaceId:number;apiKey:string;revision:number}){
  const [offset,setOffset]=useState(0);
  const [retry,setRetry]=useState(0);
  const [history,setHistory]=useState<{key:string;revision:number;offset:number;retry:number;data:PortHistory|null;error:string}|null>(null);
  const [events,setEvents]=useState<{key:string;revision:number;retry:number;data:PortEvents|null;error:string}|null>(null);
  useEffect(()=>{
    const c=new AbortController();
    fetchPortHistory(interfaceId,apiKey,c.signal,offset).then(data=>{
      if(!c.signal.aborted)setHistory({key:apiKey,revision,offset,retry,data,error:''});
    }).catch(e=>{if(!c.signal.aborted)setHistory({key:apiKey,revision,offset,retry,data:null,error:e instanceof Error?e.message:'History unavailable'});});
    return()=>c.abort();
  },[interfaceId,apiKey,revision,offset,retry]);
  useEffect(()=>{
    const c=new AbortController();
    fetchPortEvents(interfaceId,apiKey,c.signal).then(data=>{
      if(!c.signal.aborted)setEvents({key:apiKey,revision,retry,data,error:''});
    }).catch(e=>{if(!c.signal.aborted)setEvents({key:apiKey,revision,retry,data:null,error:e instanceof Error?e.message:'Events unavailable'});});
    return()=>c.abort();
  },[interfaceId,apiKey,revision,retry]);
  const h=history&&history.key===apiKey&&history.revision===revision&&history.offset===offset&&history.retry===retry?history:null;
  const e=events&&events.key===apiKey&&events.revision===revision&&events.retry===retry?events:null;
  const sample=h?.data?.samples[0],rates=sample?.rates;
  return <section className="port-dashboard" aria-label="Port monitoring">
    <h3>Port monitoring</h3>
    <button onClick={()=>setRetry(n=>n+1)}>Refresh port history</button>
    {!h?<p role="status">Loading port history…</p>:h.error?<p role="alert">{h.error}</p>:null}
    {h?.data&&<>
      <p>{h.data.total} recorded samples · Page {Math.floor(offset/100)+1}</p>
      {!sample?<p>No recorded port samples on this page.</p>:<>
        <p>Last sample on this page: {new Date(sample.collected_at).toLocaleString()} · {sample.oper_status}</p>
        <dl className="port-metrics">
          {[
            ['RX traffic',format(rates?.rx_bps,'Mbps',1e6)],['TX traffic',format(rates?.tx_bps,'Mbps',1e6)],
            ['RX utilization',format(rates?.rx_utilization_percent,'%')],['TX utilization',format(rates?.tx_utilization_percent,'%')],
            ['RX errors',format(rates?.rx_errors_per_second,'/s')],['TX errors',format(rates?.tx_errors_per_second,'/s')],
            ['RX discards',format(rates?.rx_discards_per_second,'/s')],['TX discards',format(rates?.tx_discards_per_second,'/s')],
            ['RX bytes',sample.rx_bytes??'Unknown'],['TX bytes',sample.tx_bytes??'Unknown'],
          ].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
        <p>Rate quality: {rates?.quality??'unknown'}</p>
        <TrafficChart samples={h.data.samples}/>
        <details><summary>Recorded sample history</summary>
          {h.data.samples.map(s=><p key={s.id}>{new Date(s.collected_at).toLocaleString()} · {s.oper_status} · RX {format(s.rates.rx_bps,'Mbps',1e6)} · TX {format(s.rates.tx_bps,'Mbps',1e6)} · {s.event?.event_type??'No observed transition'}</p>)}
        </details>
      </>}
      <div className="topology-controls"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-100))}>Previous samples</button><button disabled={offset+100>=h.data.total} onClick={()=>setOffset(n=>n+100)}>Next samples</button></div>
    </>}
    <h3>Recent port transitions</h3>
    {!e?<p role="status">Loading port events…</p>:e.error?<p role="alert">{e.error}</p>:null}
    {e?.data&&<>
      <p>{e.data.transition_count} observed transitions in {e.data.window_seconds/60} minutes · {e.data.sample_count} samples</p>
      {e.data.sample_count===0?<p>No recent observations.</p>:e.data.events.length===0?<p>No observed transitions in this window.</p>:null}
      {e.data.events.slice(0,20).map(event=><p key={event.observed_at}>{event.event_type==='link_up'?'Link UP':'Link DOWN'} · {new Date(event.observed_at).toLocaleString()}</p>)}
      {e.data.events.length>20&&<p>Showing latest 20 transitions.</p>}
    </>}
  </section>;
}
