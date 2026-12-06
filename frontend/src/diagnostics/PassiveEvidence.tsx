import type {Evidence, Passive} from './types';

export function EvidenceDetails({evidence}:{evidence:Evidence}) {
 return <dl className="diagnostic-fields">
  <dt>Recorded state</dt><dd>{evidence.state}</dd>
  <dt>Freshness</dt><dd>{evidence.freshness}</dd>
  <dt>Observed at</dt><dd>{evidence.observed_at ?? 'Not observed'}</dd>
  <dt>Source</dt><dd>{evidence.source} #{evidence.observation_id ?? 'Unknown'}</dd>
  <dt>Latency</dt><dd>{evidence.latency_ms !== null ? evidence.latency_ms + ' ms' : 'Unknown'}</dd>
  <dt>Latency upper bound</dt><dd>{evidence.latency_upper_bound_ms !== null ? evidence.latency_upper_bound_ms + ' ms' : 'Unknown'}</dd>
  <dt>Historical target identity</dt><dd>Not verified</dd>
 </dl>;
}

export function PassiveEvidence({data}:{data:Passive}) {
 const incidents = [...data.incidents.device, ...data.incidents.services, ...data.incidents.ports];
 const truncated = data.services_truncated || data.incidents.device_truncated ||
  data.incidents.services_truncated || data.incidents.ports_truncated ||
  data.topology.interfaces_truncated || data.topology.neighbors_truncated;
 return <section aria-label="Passive evidence" className="diagnostic-stack">
  <div className="panel">
   <h2>Passive evidence</h2>
   <p>Recorded observations only. No live network probes were performed.</p>
   <p>Inventory IP: {data.current_ip} / Snapshot: {data.observed_at}</p>
   <p>Freshness threshold: {data.freshness_seconds} seconds at snapshot time.</p>
   {truncated && <p role="status">Evidence is bounded; some records are omitted.</p>}
   <h3>Device health / ICMP</h3>
   <EvidenceDetails evidence={data.health}/>
  </div>
  <div className="panel">
   <h2>Service observations</h2>
   {!data.services.length && <p>No recorded service evidence.</p>}
   {data.services.map(service=><details key={service.service_id}>
    <summary>Service #{service.service_id} / {service.protocol.toUpperCase()} / {service.enabled?'Enabled':'Disabled'}</summary>
    <EvidenceDetails evidence={service.observation}/>
   </details>)}
   {data.services_truncated && <p>Additional service records omitted.</p>}
  </div>
  <div className="panel">
   <h2>Recorded open incidents</h2>
   <p>Recorded open status is not proof of current impact.</p>
   {!incidents.length && <p>No open incident records in this snapshot.</p>}
   {incidents.map(incident=><details key={incident.source+':'+incident.incident_id}>
    <summary>{incident.source} #{incident.incident_id}</summary>
    <dl className="diagnostic-fields">
     <dt>Subject</dt><dd>{incident.subject_id}</dd>
     <dt>Started</dt><dd>{incident.started_at}</dd>
     <dt>Timestamp validity</dt><dd>{incident.timestamp_valid?'Valid':'Unverified'}</dd>
     <dt>Current impact</dt><dd>Not verified</dd>
    </dl>
   </details>)}
  </div>
  <div className="panel">
   <h2>Topology context</h2>
   <p>Recorded topology does not establish a verified forwarding path.</p>
   <h3>Interfaces</h3>
   {!data.topology.interfaces.length && <p>No interface observations.</p>}
   {data.topology.interfaces.map(item=><details key={item.interface_id}>
    <summary>Interface #{item.interface_id} / {item.oper_status} / {item.freshness}</summary>
    <dl className="diagnostic-fields"><dt>Collector</dt><dd>{item.collector}</dd>
     <dt>Administrative status</dt><dd>{item.admin_status}</dd>
     <dt>Operational status</dt><dd>{item.oper_status}</dd>
     <dt>Observed</dt><dd>{item.observed_at}</dd>
     <dt>Identity</dt><dd>Not verified</dd></dl>
   </details>)}
   <h3>Neighbors</h3>
   {!data.topology.neighbors.length && <p>No neighbor observations.</p>}
   {data.topology.neighbors.map(item=><details key={item.observation_id}>
    <summary>{item.protocol} #{item.observation_id} / {item.freshness}{item.expired?' / Expired':''}</summary>
    <dl className="diagnostic-fields"><dt>Local interface</dt><dd>{item.local_interface_id}</dd>
     <dt>Remote device UUID</dt><dd>{item.remote_device_uid??'Unknown'}</dd>
     <dt>Observed</dt><dd>{item.observed_at}</dd><dt>Expires</dt><dd>{item.expires_at}</dd></dl>
   </details>)}
   <h3>Collection runs</h3>
   {!data.topology.collections.length && <p>No collection records.</p>}
   {data.topology.collections.map(item=><details key={item.collector+':'+item.run_id}>
    <summary>{item.collector} #{item.run_id} / {item.outcome}</summary>
    <dl className="diagnostic-fields"><dt>Finished</dt><dd>{item.finished_at}</dd>
     <dt>Freshness</dt><dd>{item.freshness}</dd></dl>
   </details>)}
  </div>
 </section>;
}
