import type {Correlation} from './types';

const labels:Record<string,string>={
 icmp_filtering_possible:'Possible ICMP filtering',
 service_issue_possible:'Possible service issue',
 interface_issue_possible:'Possible interface issue',
 concurrent_incidents_possible:'Possible concurrent incidents',
};
export function IncidentCorrelation({data}:{data:Correlation}){
 return <section className="panel diagnostic-stack" aria-label="Incident correlation">
  <h2>Incident correlation</h2>
  <p>Hypotheses derived from recorded evidence, not confirmed root causes. No network probes were performed.</p>
  <p>Snapshot: {data.observed_at}</p>
  {data.truncated&&<p role="status">Evidence or hypothesis list is incomplete.</p>}
  {!data.hypotheses.length&&<p>No supported hypotheses in this snapshot. This does not prove the device is healthy.</p>}
  {data.hypotheses.map((h,i)=><details key={h.code+':'+i}>
   <summary>{labels[h.code]??h.code}</summary>
   <h3>Evidence references</h3><ul>{h.evidence.map((e,j)=><li key={j}>{e.source} #{e.observation_id}</li>)}</ul>
   <h3>Alternative explanations</h3><ul>{h.alternatives.map(a=><li key={a}>{a}</li>)}</ul>
   <h3>Limitations</h3><ul>{h.limitations.map(l=><li key={l}>{l}</li>)}</ul>
   <p>Root cause: not confirmed.</p>
  </details>)}
  <h3>Missing evidence</h3>
  {data.missing_evidence.length?<ul>{data.missing_evidence.map(m=><li key={m}>{m}</li>)}</ul>:<p>No missing evidence reported by the current rules.</p>}
 </section>;
}
