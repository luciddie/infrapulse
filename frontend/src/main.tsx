import React, {Suspense,lazy,useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Activity, ArrowUpRight, Check, CircleAlert, Download, Menu, Network, Search, Server, Settings, RefreshCw, Shield, Table, LayoutGrid, X, Clock, Database} from 'lucide-react';
import './style.css';
import './operations/operator-workspace.css';
import './operations/intelligence-workspace.css';
import './operations/admin-workspace.css';
import './navigation/workspace-navigation.css';
import './devices/device-inventory.css';
import {DeviceInventoryView} from './devices/DeviceInventoryView';
import {WorkspaceSidebar, workspacePages, type WorkspacePage} from './navigation/WorkspaceSidebar';
import {AccountSecurityPanel} from './auth/AccountSecurityPanel';
import {UserManagementPanel} from './auth/UserManagementPanel';
import {AuthGate} from './auth/AuthGate';
import {AuthUser, fetchAuthStatus, installAuthFetchInterceptor, logoutSession} from './auth/api';
import {ConnectionMap} from './topology/ConnectionMap';
import {AdvancedDashboard} from './dashboard/AdvancedDashboard';
import {BulkDeviceBar, CsvImportPanel, DeviceIntelligenceSection} from './devices/DeviceIntelligenceTools';
import {HotelRoomsPage, CategoryFleetPage, IntegrationsPage, ReportsPage} from './hotel/HotelPages';

const DiagnosticsPage=lazy(()=>import('./diagnostics/DiagnosticsPage').then(m=>({default:m.DiagnosticsPage})));
const OperationsPage=lazy(()=>import('./operations/OperationsPage').then(m=>({default:m.OperationsPage})));
const TopologyPage=lazy(()=>import('./topology/TopologyPage').then(m=>({default:m.TopologyPage})));
const PortIncidents=lazy(()=>import('./topology/PortIncidents').then(m=>({default:m.PortIncidents})));
const ConfigurationBackups=lazy(()=>import('./topology/ConfigurationBackups').then(m=>({default:m.ConfigurationBackups})));
const ConfigurationChanges=lazy(()=>import('./topology/ConfigurationChanges').then(m=>({default:m.ConfigurationChanges})));
const VlanIntelligence=lazy(()=>import('./topology/VlanIntelligence').then(m=>({default:m.VlanIntelligence})));
const Maintenance=lazy(()=>import('./topology/Maintenance').then(m=>({default:m.Maintenance})));
const StorageManagement=lazy(()=>import('./topology/StorageManagement').then(m=>({default:m.StorageManagement})));
const AgentsPage=lazy(()=>import('./agents/AgentsPage').then(m=>({default:m.AgentsPage})));
const MonitoringPoliciesPanel=lazy(()=>import('./monitoring/MonitoringPoliciesPanel').then(m=>({default:m.MonitoringPoliciesPanel})));
const SlaAnalyticsPanel=lazy(()=>import('./monitoring/SlaAnalyticsPanel').then(m=>({default:m.SlaAnalyticsPanel})));
const ReportsCenter=lazy(()=>import('./reports/ReportsCenter').then(m=>({default:m.ReportsCenter})));
const IncidentCenter=lazy(()=>import('./incidents/IncidentCenter').then(m=>({default:m.IncidentCenter})));
const SitesPage=lazy(()=>import('./sites/SitesPage').then(m=>({default:m.SitesPage})));
const ChangeStreamPanel=lazy(()=>import('./events/ChangeStreamPanel').then(m=>({default:m.ChangeStreamPanel})));
const DeviceInspectorDrawer=lazy(()=>import('./devices/DeviceInspectorDrawer').then(m=>({default:m.DeviceInspectorDrawer})));

type Metadata={site:string|null;display_name:string|null;category:string|null;location:string|null;floor:string|null;zone:string|null;asset_tag:string|null;notes:string|null};
type Device=Partial<Metadata>&{id:number;device_uid?:string;ip_address:string;hostname:string|null;vendor:string|null;mac_address:string|null;status:string;last_seen:string|null;first_seen?:string|null;created_at?:string|null;updated_at?:string|null};
type Inventory={total:number;devices:Device[]};
type Page=WorkspacePage;
type Summary={total:number;online:number;offline:number;unknown:number};
type FreshnessSummary={queue:{queued:number;running:number;failed:number};devices:Array<{state:string}>};
type State={inventory:Inventory;ready:boolean;summary:Summary|null};
async function request<T>(path:string,key:string,signal:AbortSignal):Promise<T>{
 const response=await fetch(path,{signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),headers:key?{'X-API-Key':key}:{},cache:'no-store'});
 if(!response.ok)throw new Error(response.status===401?'API key required or incorrect':`Request failed (${response.status})`);
 return response.json() as Promise<T>;
}
const VALID_PAGES:Page[]=workspacePages;
function readSavedPage():Page{
 try{
  const hash=decodeURIComponent(window.location.hash.replace(/^#/,''));
  if(VALID_PAGES.includes(hash as Page))return hash as Page;
 }catch{}
 return 'Overview';
}
function App(){
 const [page,setPage]=useState<Page>(readSavedPage);
 const [authChecking,setAuthChecking]=useState(true);
 const [authRevision,setAuthRevision]=useState(0);
 const [activeSiteId,setActiveSiteId]=useState<number|null>(null);
 const [sitesList,setSitesList]=useState<Array<{id:number;name:string;code:string}>>([]);
 const [backendUnavailable,setBackendUnavailable]=useState(false);
 const [apiAuthEnabled,setApiAuthEnabled]=useState(false);
 const [needsSetup,setNeedsSetup]=useState(false);
 const [setupRequiresToken,setSetupRequiresToken]=useState(false);
 const [authUser,setAuthUser]=useState<AuthUser|null>(null);
 const [sessionExpiresAt,setSessionExpiresAt]=useState<string|undefined>(undefined);
 const [sessionRememberMe,setSessionRememberMe]=useState<boolean|undefined>(undefined);
 const [authNotice,setAuthNotice]=useState('');
 const [data,setData]=useState<State|null>(null);
 const [error,setError]=useState('');
 const [loading,setLoading]=useState(true);
 const [key,setKey]=useState('');
 const [draft,setDraft]=useState('');
 const [revision,setRevision]=useState(0);
 const [query,setQuery]=useState('');
 const [statusFilter,setStatusFilter]=useState('all');
 const [vendorFilter,setVendorFilter]=useState('all');
 const [categoryFilter,setCategoryFilter]=useState('all');
 const [siteFilter,setSiteFilter]=useState('all');
 const [deviceFacets,setDeviceFacets]=useState<{vendors:string[];categories:string[];sites:string[]}>({vendors:[],categories:[],sites:[]});
 const [deviceViewMode,setDeviceViewMode]=useState<'cards'|'table'>('cards');
 const [mobileFiltersOpen,setMobileFiltersOpen]=useState(false);
 const [sortBy,setSortBy]=useState('ip');
 const [inventoryPage,setInventoryPage]=useState(0);
 const [pageSize,setPageSize]=useState(24);
 const [selected,setSelected]=useState<Device|null>(null);
 const [selectedIds,setSelectedIds]=useState<number[]>([]);
 const [monitorDevice,setMonitorDevice]=useState<Device|null>(null);
 const [monitoringTab,setMonitoringTab]=useState<'policies'|'sla'>('policies');
 const [mobileNavOpen,setMobileNavOpen]=useState(false);
 const [compactSidebar,setCompactSidebar]=useState(false);
 const mobileNavButton=useRef<HTMLButtonElement>(null);
 const sitesReqSeq=useRef(0);
 const dataReqSeq=useRef(0);
 const invReqSeq=useRef(0);
 function clearWorkspaceData(){
  setData(null);
  setInventory(null);
  setFreshness(null);
  setSitesList([]);
  setActiveSiteId(null);
  setSelected(null);
  setSelectedIds([]);
  setMonitorDevice(null);
  setDeviceFacets({vendors:[],categories:[],sites:[]});
 }
 useEffect(()=>{
  const breakpoint=window.matchMedia('(max-width: 650px)');
  const closeOnDesktop=()=>{if(!breakpoint.matches)setMobileNavOpen(false)};
  breakpoint.addEventListener('change',closeOnDesktop);
  return()=>breakpoint.removeEventListener('change',closeOnDesktop);
 },[]);
 const [freshness,setFreshness]=useState<FreshnessSummary|null>(null);
 const [siteInfo,setSiteInfo]=useState<{site_name?:string;deployment_profile?:string}|null>(null);
 const canFetchApp=!authChecking&&!backendUnavailable&&(!apiAuthEnabled||Boolean(authUser)||Boolean(key));
 useEffect(()=>{
  if(!canFetchApp)return;
  const c=new AbortController();
  request<{site_name?:string;deployment_profile?:string}>('/api/system/info',key,c.signal)
   .then(info=>{if(!c.signal.aborted&&info?.deployment_profile)setSiteInfo(info);})
   .catch(()=>{});
  return()=>c.abort();
 },[key,revision,canFetchApp]);
 useEffect(()=>{
  try{
   const nextHash=page==='Overview'?'':'#'+encodeURIComponent(page);
   if(window.location.hash!==nextHash)window.history.replaceState(null,'',nextHash||window.location.pathname+window.location.search);
  }catch{}
 },[page]);
 useEffect(()=>{
  installAuthFetchInterceptor(()=>{
   setAuthUser(null);
   clearWorkspaceData();
   setAuthNotice('Your session expired or was revoked. Sign in again to continue.');
  });
  const c=new AbortController();
  setAuthChecking(true);
  setBackendUnavailable(false);
  fetchAuthStatus(c.signal).then(result=>{
   if(c.signal.aborted)return;
   setBackendUnavailable(result.backendUnavailable);
   if(result.status){
    setApiAuthEnabled(result.status.api_auth_enabled);
    setNeedsSetup(result.status.needs_setup);
    setSetupRequiresToken(Boolean(result.status.setup_requires_token));
    setAuthUser(result.status.authenticated?result.status.user:null);
    setSessionExpiresAt(result.status.session_expires_at);
    setSessionRememberMe(result.status.remember_me);
   }
  }).finally(()=>{if(!c.signal.aborted)setAuthChecking(false);});
  return()=>c.abort();
 },[authRevision]);
 async function handleLogout(){
  await logoutSession();
  setAuthUser(null);
  setSessionExpiresAt(undefined);
  setSessionRememberMe(undefined);
  setAuthNotice('');
  setKey('');
  clearWorkspaceData();
 }
 function metadataSaved(updated:Device){
  setSelected(old=>old?.id===updated.id?updated:old);
  setInventory(old=>old?{...old,devices:old.devices.map(d=>d.id===updated.id?updated:d)}:null);
  setData(old=>old?{...old,inventory:{...old.inventory,devices:old.inventory.devices.map(d=>d.id===updated.id?updated:d)}}:null);
  setMonitorDevice(old=>old?.id===updated.id?updated:old);
  setRevision(n=>n+1);
 }
 const [inventory,setInventory]=useState<Inventory|null>(null);
 const [inventoryBusy,setInventoryBusy]=useState(true);
 const [inventoryError,setInventoryError]=useState('');
 const [scanId,setScanId]=useState('');
 const [scanStatus,setScanStatus]=useState<RecordRow|null>(null);
 const [submitting,setSubmitting]=useState(false);
 const [scanError,setScanError]=useState('');
 const [uncertain,setUncertain]=useState(false);
 const [pollRevision,setPollRevision]=useState(0);
 useEffect(()=>{
  if(!scanId)return;const c=new AbortController();let timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const x=await request<RecordRow>('/api/scans/'+encodeURIComponent(scanId),key,c.signal);if(c.signal.aborted)return;setScanStatus(x);setScanError('');if(['queued','pending','running'].includes(String(x.status)))timer=setTimeout(poll,1500);}catch(e){if(!c.signal.aborted)setScanError('Scan status unavailable. Retry status before starting another scan.');}}
  void poll();return()=>{c.abort();clearTimeout(timer);};
 },[scanId,key,pollRevision]);
 async function submitScan(network:string,interfaceIp:string,workers=8,resolveDns=false){
  if(submitting||scanId||uncertain)return;
  setSubmitting(true);setScanError('');
  try{
   const response=await fetch('/api/scan',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json',...(key?{'X-API-Key':key}:{})},body:JSON.stringify({network:network.trim(),resolve_dns:resolveDns,workers,allow_large_scan:false,...(interfaceIp?{interface_ip:interfaceIp}:{}),...(activeSiteId!==null?{site_id:activeSiteId}:{})})});
   if(!response.ok){if(response.status>=500){setUncertain(true);throw Error('Scan outcome unknown. Check History before trying again.');}throw Error('Scan rejected ('+response.status+'). Check History for any active scan.');}
   const x=await response.json();if(typeof x.scan_id!=='string'||!x.scan_id){setUncertain(true);throw Error('Scan outcome unknown. Check History before trying again.');}setScanId(x.scan_id);
  }catch(e){if(e instanceof Error&&e.message.startsWith('Scan ')){setScanError(e.message);}else{setUncertain(true);setScanError('Scan outcome unknown. Check History before trying again.');}}finally{setSubmitting(false)}
 }
 useEffect(()=>{
  if(!canFetchApp)return;
  let timer:ReturnType<typeof setTimeout>|null=null;
  const scheduleRefresh=()=>{
   if(document.visibilityState==='hidden')return;
   if(timer!==null)clearTimeout(timer);
   timer=setTimeout(()=>{
    timer=null;
    if(document.visibilityState!=='hidden'){
     setRevision(n=>n+1);
    }
   },80);
  };
  const onFocus=()=>scheduleRefresh();
  const onVisibility=()=>{if(document.visibilityState==='visible')scheduleRefresh();};
  window.addEventListener('focus',onFocus);
  document.addEventListener('visibilitychange',onVisibility);
  return()=>{
   if(timer!==null)clearTimeout(timer);
   window.removeEventListener('focus',onFocus);
   document.removeEventListener('visibilitychange',onVisibility);
  };
 },[canFetchApp]);
 useEffect(()=>{if(!authChecking&&!canFetchApp)clearWorkspaceData();},[authChecking,canFetchApp]);
 useEffect(()=>{if(!canFetchApp){setSitesList([]);return;}const c=new AbortController();const seq=++sitesReqSeq.current;
 request<{sites:Array<{id:number;name:string;code:string}>}>('/api/sites',key,c.signal)
  .then(res=>{if(!c.signal.aborted&&seq===sitesReqSeq.current&&Array.isArray(res?.sites)){setSitesList(res.sites);if(activeSiteId!==null&&!res.sites.some(s=>s.id===activeSiteId))setActiveSiteId(null);}})
  .catch(()=>{if(!c.signal.aborted&&seq===sitesReqSeq.current){setSitesList([]);setActiveSiteId(null);}});
 return()=>c.abort();},[key,revision,canFetchApp]);
 useEffect(()=>{if(!canFetchApp){setLoading(false);return;}const c=new AbortController();const seq=++dataReqSeq.current;setLoading(true);setError('');setData(null);
 const siteQ=activeSiteId!==null?`&site_id=${activeSiteId}`:'';
 const sumQ=activeSiteId!==null?`?site_id=${activeSiteId}`:'';
 Promise.all([request<Inventory>('/api/devices?limit=500&sort=last_seen&direction=desc'+siteQ,key,c.signal),request<{status:string}>('/ready',key,c.signal),request<Summary>('/api/devices/summary'+sumQ,key,c.signal).catch(()=>null)])
 .then(([inventory,ready,summary])=>{if(!c.signal.aborted&&seq===dataReqSeq.current){setData({inventory,ready:ready.status==='ready',summary});setSelected(old=>old&&inventory.devices.some(d=>d.id===old.id)?old:null);setSelectedIds(old=>old.filter(id=>inventory.devices.some(d=>d.id===id)));setMonitorDevice(old=>old&&inventory.devices.some(d=>d.id===old.id)?old:null);}})
 .catch(e=>{if(!c.signal.aborted&&seq===dataReqSeq.current){setError(String(e.message));setData(null);setFreshness(null);setSelected(null);setSelectedIds([]);setMonitorDevice(null);}})
 .finally(()=>{if(!c.signal.aborted&&seq===dataReqSeq.current)setLoading(false);});return()=>c.abort();},[key,revision,canFetchApp,activeSiteId]);
 useEffect(()=>{
  if(page!=='Overview'||!canFetchApp)return;
  const c=new AbortController();
  fetch('/api/monitoring-policies/freshness?limit=500',{signal:AbortSignal.any([c.signal,AbortSignal.timeout(3000)]),headers:key?{'X-API-Key':key}:{},cache:'no-store'})
   .then(r=>r.ok?r.json() as Promise<FreshnessSummary>:null)
   .then(x=>{if(!c.signal.aborted&&x&&Array.isArray(x.devices)&&x.queue)setFreshness(x);else if(!c.signal.aborted)setFreshness(null);})
   .catch(()=>{if(!c.signal.aborted)setFreshness(null);});
  return()=>c.abort();
 },[page,key,revision,canFetchApp]);
 const devices=data?.inventory.devices??[];
 const complete=data!==null&&(data.summary!==null||data.inventory.total===devices.length);
 const online=data?.summary?.online??devices.filter(d=>d.status==='online').length;
 const offline=data?.summary?.offline??devices.filter(d=>d.status==='offline').length;
 useEffect(()=>{
  if(page!=='Devices'||!canFetchApp)return;
  const c=new AbortController();
  request<{vendors:string[];categories:string[];sites:string[]}>('/api/devices/facets',key,c.signal)
   .then(res=>{if(!c.signal.aborted&&res)setDeviceFacets({vendors:res.vendors??[],categories:res.categories??[],sites:res.sites??[]});})
   .catch(()=>{});
  return()=>c.abort();
 },[page,key,revision,canFetchApp]);
 useEffect(()=>{
  if(page!=='Devices')return;
  const c=new AbortController();const seq=++invReqSeq.current;setInventory(null);setInventoryBusy(true);setInventoryError('');
  const params=new URLSearchParams({limit:String(pageSize),offset:String(inventoryPage*pageSize),sort:sortBy==='recent'?'last_seen':sortBy,direction:sortBy==='recent'?'desc':'asc'});
  if(query.trim())params.set('q',query.trim());
  if(statusFilter!=='all')params.set('status',statusFilter);
  if(vendorFilter!=='all')params.set('vendor',vendorFilter);
  if(categoryFilter!=='all')params.set('category',categoryFilter);
  if(siteFilter!=='all')params.set('site',siteFilter);
  if(activeSiteId!==null)params.set('site_id',String(activeSiteId));
  const timer=setTimeout(()=>{
   request<Inventory>('/api/devices?'+params,key,c.signal).then(result=>{
    if(c.signal.aborted||seq!==invReqSeq.current)return;
    const last=Math.max(0,Math.ceil(result.total/pageSize)-1);
    if(inventoryPage>last){setInventoryPage(last);return}
    setInventory(result);
    setSelected(old=>old&&result.devices.some(d=>d.id===old.id)?old:null);
    setSelectedIds(old=>old.filter(id=>result.devices.some(d=>d.id===id)));
   }).catch(e=>{if(!c.signal.aborted&&seq===invReqSeq.current){setInventoryError(e.message);setInventory(null);setSelected(null);setSelectedIds([]);}}).finally(()=>{if(!c.signal.aborted&&seq===invReqSeq.current)setInventoryBusy(false)});
  },200);
  return()=>{clearTimeout(timer);c.abort()};
 },[page,query,statusFilter,vendorFilter,categoryFilter,siteFilter,activeSiteId,sortBy,pageSize,inventoryPage,key,revision]);
 const visibleDevices=inventory?.devices??[];
 const filteredTotal=inventory?.total??0;
 const pageCount=Math.max(1,Math.ceil(filteredTotal/pageSize));
 const currentPage=inventoryPage;
 const monitorDevices=monitorDevice&&!devices.some(d=>d.id===monitorDevice.id)?[monitorDevice,...devices]:devices;
 const display=(v:number)=>data?String(v):'-';
 const closeMobileNavigation=()=>{setMobileNavOpen(false);requestAnimationFrame(()=>mobileNavButton.current?.focus());};
 const open=(p:typeof page)=>{setPage(p);setSelected(null);if(p==='Overview'&&page!=='Overview')setRevision(n=>n+1);if(mobileNavOpen)closeMobileNavigation();};
 if(authChecking){
  return <div className="auth-screen"><div className="panel auth-card"><p role="status" className="muted">Checking session...</p></div></div>;
 }
 if(backendUnavailable){
  return <div className="auth-screen"><div className="panel auth-card"><span className="eyebrow">CONNECTION / UNAVAILABLE</span><h1>Backend unavailable</h1><p className="muted">InfraPulse cannot reach the API server right now. Check that the backend container is running and healthy, then retry.</p><div className="actions"><button type="button" onClick={()=>setAuthRevision(n=>n+1)}><RefreshCw size={16}/>Retry connection</button></div></div></div>;
 }
 if(apiAuthEnabled&&!authUser&&!key){
  return <AuthGate needsSetup={needsSetup} setupRequiresToken={setupRequiresToken} notice={authNotice} onAuthenticated={res=>{setNeedsSetup(false);setSetupRequiresToken(false);setAuthUser(res.user);setSessionExpiresAt(res.session_expires_at);setSessionRememberMe(res.remember_me);setAuthNotice('');setRevision(n=>n+1);}}/>;
 }
 return <div className={compactSidebar?'shell compact':'shell'}><WorkspaceSidebar page={page} compact={compactSidebar} mobileOpen={mobileNavOpen} user={authUser} connected={Boolean(data?.ready)} loading={loading} siteName={siteInfo?.site_name||'Infrastructure workspace'} onNavigate={open} onToggleCompact={()=>setCompactSidebar(v=>!v)} onCloseMobile={closeMobileNavigation} onLogout={()=>void handleLogout()}/>
 <main inert={mobileNavOpen}><header className="workspace-topbar"><button ref={mobileNavButton} type="button" className="icon-btn mobile-nav-btn" aria-label="Toggle navigation" aria-expanded={mobileNavOpen} onClick={()=>setMobileNavOpen(v=>!v)}>{mobileNavOpen?<X size={18}/>:<Menu size={18}/>}</button><label className="search"><Search size={18}/><input aria-label="Search all devices" maxLength={255} placeholder="Search devices, IP, vendors..." value={query} onChange={e=>{setQuery(e.target.value);setInventoryPage(0);setSelected(null);setPage('Devices')}}/></label><select aria-label="Active site" className="site-switcher" value={activeSiteId??''} onChange={e=>{const val=e.target.value?Number(e.target.value):null;setActiveSiteId(val);setInventoryPage(0);setSelected(null);}}><option value="">All sites</option>{sitesList.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select><button className="icon-btn" aria-label="Refresh data" onClick={()=>{setInventoryPage(0);setRevision(n=>n+1)}}><RefreshCw size={18}/></button><button className="avatar" aria-label="Connection settings" onClick={()=>open('Settings')}><Shield size={18}/></button></header>
 {error&&<div role="alert" className="notice"><CircleAlert size={20}/><span>{error}. Check the local API connection or enter an API key in Settings.</span><button onClick={()=>open('Settings')}>Settings</button></div>}
 {loading&&<p role="status" className="muted">Connecting to infrastructure...</p>}
 {page==='Overview'&&<><section className="hero"><span className="eyebrow">INFRASTRUCTURE / OVERVIEW</span><h1>{data?.ready?'Your infrastructure.':'Infrastructure at a glance.'}</h1><p>{data?.ready?'Connected to InfraPulse. Explore your discovered devices.':'Connect to your API to see real infrastructure data.'}</p></section>
 <div className="metrics">{[{label:'Devices',value:display(data?.summary?.total??data?.inventory.total??0),Icon:Server,detail:'Discovered inventory'},{label:complete?'Online':'Online (loaded)',value:display(online),Icon:Check,detail:'Reported status',tone:'green'},{label:complete?'Offline':'Offline (loaded)',value:display(offline),Icon:CircleAlert,detail:'Reported status',tone:'red'},{label:'Unknown'+(complete?'':' (loaded)'),value:display(data?.summary?.unknown??devices.filter(d=>!['online','offline'].includes(d.status)).length),Icon:Server,detail:'No known status'},{label:'API status',value:data?.ready?'Ready':'-',Icon:Activity,detail:'Database readiness'}].map(({label,value,Icon,detail,tone})=><article className="metric panel" key={label}><div className={'metric-icon '+(tone??'')}><Icon size={23}/></div><div><strong>{value}</strong><span>{label}</span><small>{detail}</small></div></article>)}</div>
  <div className="overview-grid"><section className="panel canvas"><div className="panel-head"><div><h2>Network Canvas</h2><p>Interactive device &amp; link connection map (click a node to inspect)</p></div><div className="actions" style={{marginTop:0}}><button onClick={()=>open('Topology')}>Full Topology <ArrowUpRight size={15}/></button><button onClick={()=>open('Devices')}>All devices <ArrowUpRight size={15}/></button></div></div><ConnectionMap devices={devices} apiKey={key} revision={revision} compact onSelectDevice={d=>setSelected(d as Device)}/></section>
 <div className="right"><section className="panel"><div className="panel-head"><div><h2>Recently seen</h2><p>Last reported device timestamps</p></div><Clock size={18}/></div>{[...devices].sort((a,b)=>(b.last_seen??'').localeCompare(a.last_seen??'')).slice(0,4).map(d=><button className="activity-row" key={d.id} onClick={()=>setSelected(d)}><i className={'dot '+(d.status==='online'?'good':'')}/><span><strong>{d.hostname??d.ip_address}</strong><small>{d.last_seen?new Date(d.last_seen).toLocaleString():'No timestamp'}</small></span></button>)}{devices.length===0&&<p className="empty">No records to display.</p>}</section>{freshness&&Array.isArray(freshness.devices)&&freshness.queue&&<section className="panel"><div className="panel-head"><div><h2>Monitoring freshness</h2><p>Live policy &amp; queue state</p></div><button onClick={()=>open('Monitoring')}>Monitoring <ArrowUpRight size={15}/></button></div><div className="freshness-mini-grid"><div className="freshness-tile"><strong className="green">{freshness.devices.filter(d=>d.state==='online').length}</strong><small>Fresh online</small></div><div className="freshness-tile"><strong>{freshness.devices.filter(d=>d.state==='stale').length}</strong><small>Stale</small></div><div className="freshness-tile"><strong>{freshness.devices.filter(d=>d.state==='monitoring_paused'||d.state==='agent_unavailable').length}</strong><small>Paused / Unavail</small></div><div className="freshness-tile"><strong>{freshness.queue.queued+freshness.queue.running}</strong><small>Active queue</small></div></div></section>}<section className="panel"><h2>Quick actions</h2><div className="actions-grid"><button onClick={()=>open('Devices')}><Server size={18}/>Devices</button><button onClick={()=>setRevision(n=>n+1)}><RefreshCw size={18}/>Refresh</button><button onClick={()=>open('Settings')}><Settings size={18}/>Settings</button></div></section></div></div><AdvancedDashboard apiKey={key} revision={revision} onNavigate={open}/></>}
 {page==='Devices'&&<section><div className="hero"><span className="eyebrow">INFRASTRUCTURE / INVENTORY</span><h1>Devices</h1><p>{inventory?`${filteredTotal} matching devices / server-side search`:inventoryBusy?'Loading inventory...':'Inventory unavailable.'}</p></div><div className="devices-toolbar-grid inventory-workspace-toolbar"><div className={`panel inventory-tools inventory-filter-panel${mobileFiltersOpen?' filters-open':''}`}><div className="filter-heading"><h2>Inventory filters</h2><div className="filter-header-actions"><button type="button" className="mobile-filter-toggle" aria-expanded={mobileFiltersOpen} aria-controls="inventory-filter-fields" onClick={()=>setMobileFiltersOpen(open=>!open)}>{mobileFiltersOpen?'Hide filters':'Show filters'}</button><button type="button" onClick={()=>{setQuery('');setStatusFilter('all');setVendorFilter('all');setCategoryFilter('all');setSiteFilter('all');setSortBy('ip');setInventoryPage(0);setSelected(null)}}>Reset filters</button></div></div><div id="inventory-filter-fields" className="inventory-filter-fields"><label>Status<select aria-label="Filter device status" value={statusFilter} onChange={e=>{setStatusFilter(e.target.value);setInventoryPage(0);setSelected(null)}}><option value="all">All statuses</option><option value="online">Online</option><option value="offline">Offline</option><option value="unknown">Unknown</option></select></label><label>Vendor<select aria-label="Filter device vendor" value={vendorFilter} onChange={e=>{setVendorFilter(e.target.value);setInventoryPage(0);setSelected(null)}}><option value="all">All vendors</option>{deviceFacets.vendors.map(v=><option key={v} value={v}>{v}</option>)}</select></label><label>Category<select aria-label="Filter device category" value={categoryFilter} onChange={e=>{setCategoryFilter(e.target.value);setInventoryPage(0);setSelected(null)}}><option value="all">All categories</option>{deviceFacets.categories.map(c=><option key={c} value={c}>{c}</option>)}</select></label><label>Site<select aria-label="Filter device site" value={siteFilter} onChange={e=>{setSiteFilter(e.target.value);setInventoryPage(0);setSelected(null)}}><option value="all">All sites</option>{deviceFacets.sites.map(s=><option key={s} value={s}>{s}</option>)}</select></label><label>Sort by<select aria-label="Sort devices" value={sortBy} onChange={e=>{setSortBy(e.target.value);setInventoryPage(0);setSelected(null)}}><option value="ip">IP address</option><option value="hostname">Hostname</option><option value="vendor">Vendor</option><option value="recent">Last seen</option></select></label><label>Per page<select aria-label="Devices per page" value={pageSize} onChange={e=>{setPageSize(Number(e.target.value));setInventoryPage(0);setSelected(null)}}><option value={12}>12</option><option value={24}>24</option><option value={48}>48</option></select></label></div><div className="view-toggle" role="group" aria-label="Device view mode"><button type="button" className={deviceViewMode==='cards'?'active':''} aria-pressed={deviceViewMode==='cards'} onClick={()=>setDeviceViewMode('cards')}><LayoutGrid size={14}/> Cards</button><button type="button" className={deviceViewMode==='table'?'active':''} aria-pressed={deviceViewMode==='table'} onClick={()=>setDeviceViewMode('table')}><Table size={14}/> Table</button></div></div><div className="panel inventory-transfer-panel"><InventoryExport apiKey={key} query={query} status={statusFilter} vendor={vendorFilter} category={categoryFilter} site={siteFilter}/><CsvImportPanel apiKey={key} onImported={()=>setRevision(n=>n+1)}/></div></div><BulkDeviceBar selectedIds={selectedIds} apiKey={key} onClear={()=>setSelectedIds([])} onApplied={()=>{setSelectedIds([]);setRevision(n=>n+1);}}/>{inventoryError&&<p role="alert" className="notice">{inventoryError}</p>}{inventoryBusy&&<p role="status">Loading devices...</p>}<DeviceInventoryView devices={visibleDevices} selectedIds={selectedIds} mode={deviceViewMode} onInspect={setSelected} onToggleSelection={id=>setSelectedIds(current=>current.includes(id)?current.filter(value=>value!==id):[...current,id])}/>{!inventoryBusy&&!inventoryError&&inventory&&filteredTotal===0&&<p className="empty panel">No matching devices.</p>}{!inventoryBusy&&inventory&&filteredTotal>0&&<div className="panel pagination"><span aria-live="polite">Showing {currentPage*pageSize+1}-{Math.min(currentPage*pageSize+visibleDevices.length,filteredTotal)} of {filteredTotal} matching devices</span><div className="actions"><button disabled={currentPage===0} onClick={()=>setInventoryPage(currentPage-1)}>Previous</button><span>Page {currentPage+1} of {pageCount}</span><button disabled={currentPage>=pageCount-1} onClick={()=>setInventoryPage(currentPage+1)}>Next</button></div></div>}</section>}
 <Suspense fallback={<p role="status" className="muted">Loading module...</p>}>
 {(['Discovery','Monitoring','History'] as Page[]).includes(page)&&<Workspace key={page} page={page} apiKey={key} devices={monitorDevices} revision={revision} initialDeviceId={monitorDevice?String(monitorDevice.id):''} scanId={scanId} scanStatus={scanStatus} submitting={submitting} scanError={scanError} uncertain={uncertain} submitScan={submitScan} retryStatus={()=>setPollRevision(n=>n+1)} clearScan={()=>{setScanId('');setScanStatus(null);setScanError('')}} acknowledge={()=>{setUncertain(false);setScanError('')}} monitoringTab={monitoringTab} setMonitoringTab={setMonitoringTab}/>}
 {page==='Incidents'&&<IncidentCenter apiKey={key} revision={revision}/>}
 {page==='Sites'&&<SitesPage apiKey={key} revision={revision} activeSiteId={activeSiteId} isAdmin={!apiAuthEnabled||authUser?.role==='admin'||Boolean(key)} onSelectSite={id=>{setActiveSiteId(id);setInventoryPage(0);}} onSitesChanged={()=>setRevision(n=>n+1)}/>}
 {page==='Operations'&&<OperationsPage apiKey={key} revision={revision} onNavigate={open}/>}
 {page==='Diagnostics'&&<DiagnosticsPage apiKey={key} authenticated={Boolean(authUser)} devices={monitorDevices} revision={revision} initialUid={monitorDevice?.device_uid}/>}
 {page==='Storage Management'&&<StorageManagement apiKey={key} revision={revision}/>}
 {page==='Maintenance'&&<Maintenance apiKey={key} revision={revision}/>}
 {page==='VLAN Intelligence'&&<VlanIntelligence apiKey={key} revision={revision}/>}
 {page==='Configuration Changes'&&<ConfigurationChanges apiKey={key} revision={revision}/>}
 {page==='Configuration Backups'&&<ConfigurationBackups apiKey={key} revision={revision}/>}
 {page==='Port Incidents'&&<PortIncidents apiKey={key} revision={revision}/>}
 {page==='Topology'&&<TopologyPage apiKey={key} revision={revision} devices={devices}/>}
 {page==='Network Agents'&&<AgentsPage apiKey={key} revision={revision} onInventoryUpdated={()=>setRevision(n=>n+1)}/>}
 {page==='Hotel Rooms'&&<HotelRoomsPage apiKey={key} revision={revision}/>}
 {page==='Switches'&&<CategoryFleetPage title="Switches" category="Managed Switch" apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/>}
 {page==='Access Points'&&<CategoryFleetPage title="Access Points" category="Access Point" apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/>}
 {page==='IP Phones'&&<CategoryFleetPage title="IP Phones" category="IP Phone" apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/>}
 {page==='Televisions'&&<CategoryFleetPage title="Televisions" category="Smart TV" apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/>}
 {page==='Reports'&&<><ReportsCenter apiKey={key} revision={revision}/>{siteInfo?.deployment_profile!=='lab'&&<ReportsPage apiKey={key} revision={revision}/>}</>}
 {page==='Integrations'&&<IntegrationsPage apiKey={key} revision={revision}/>}
 </Suspense>
 {page==='Events'&&<section className="workspace-stack"><div className="hero"><span className="eyebrow">INFRASTRUCTURE / EVENTS</span><h1>Events</h1><p>Recorded network, topology, flapping, and availability changes</p></div><Suspense fallback={<p role="status" className="muted">Loading change stream...</p>}><ChangeStreamPanel apiKey={key} revision={revision} siteId={activeSiteId}/></Suspense><EventTimeline apiKey={key} revision={revision}/></section>}
 {page==='Assets'&&<section><div className="hero"><span className="eyebrow">INFRASTRUCTURE / ASSETS</span><h1>Assets</h1><p>Inventory groups and site distribution</p></div><AssetOverview apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/></section>}
 {page==='Conflicts'&&<section><div className="hero"><span className="eyebrow">INFRASTRUCTURE / CONFLICTS</span><h1>IP conflicts</h1><p>Conflicting network identity observations</p></div><ConflictCenter apiKey={key} revision={revision}/></section>}
 {page==='Settings'&&<section className="settings-workspace"><div className="hero"><span className="eyebrow">SYSTEM / CONNECTION</span><h1>Settings</h1><p>Account security, active sessions, and system information</p></div><div className="settings-grid"><AccountSecurityPanel user={authUser} sessionExpiresAt={sessionExpiresAt} rememberMe={sessionRememberMe} onLogout={()=>void handleLogout()} onSessionRevokedCurrent={()=>{setAuthUser(null);setAuthNotice('Current session revoked. Sign in again.');}}/><UserManagementPanel currentUser={authUser} apiKey={key} revision={revision}/><form className="panel settings api-override-panel" onSubmit={e=>{e.preventDefault();setSelected(null);setMonitorDevice(null);setKey(draft);setDraft('');setRevision(n=>n+1);}}><h2>API key override (optional)</h2><p>Not required when signed in. Kept only in memory until the page is reloaded; not stored in browser storage.</p><label>API key<input type="password" autoComplete="off" value={draft} onChange={e=>setDraft(e.target.value)}/></label><div className="actions"><button type="submit">Apply key</button><button type="button" onClick={()=>{setSelected(null);setMonitorDevice(null);setKey('');setDraft('');setRevision(n=>n+1)}}>Clear key</button></div></form><SystemInfoPanel apiKey={key} revision={revision}/></div></section>}
 {selected&&<Suspense fallback={null}><DeviceInspectorDrawer key={selected.id} device={selected} apiKey={key} revision={revision} onClose={()=>setSelected(null)} onViewMonitoring={()=>{setMonitorDevice(selected);open('Monitoring')}} onOpenDiagnostics={()=>{setMonitorDevice(selected);open('Diagnostics')}} renderIntelligence={()=><DeviceIntelligenceSection key={`intel-${selected.id}`} deviceId={selected.id} apiKey={key} revision={revision} onChanged={()=>setRevision(n=>n+1)}/>} renderEditor={()=><DeviceEditor key={`editor-${selected.id}`} device={selected} apiKey={key} onSaved={metadataSaved}/>} renderAuditHistory={()=><DeviceAuditHistory key={`audit-${selected.id}`} deviceId={selected.id} apiKey={key} revision={revision}/>} renderNetworkHistory={()=><DeviceNetworkHistory key={`network-${selected.id}`} deviceId={selected.id} apiKey={key} revision={revision}/>}/></Suspense>}
 <footer>InfraPulse  /  Obsidian workspace <span>Local workspace</span></footer></main></div>
}
function SystemInfoPanel({apiKey,revision}:{apiKey:string;revision:number}){
 const [info,setInfo]=useState<{version:string;build_sha:string;deployment_profile:string;site_name:string;oui:{available:boolean;record_count:number;updated_at:string|null;error:string|null}}|null>(null);
 const [infoLoading,setInfoLoading]=useState(true);
 useEffect(()=>{
  const c=new AbortController();setInfoLoading(true);
  request<{version:string;build_sha:string;deployment_profile:string;site_name:string;oui:{available:boolean;record_count:number;updated_at:string|null;error:string|null}}>('/api/system/info',apiKey,c.signal).then(x=>{if(!c.signal.aborted)setInfo(x)}).catch(()=>{if(!c.signal.aborted)setInfo(null)}).finally(()=>{if(!c.signal.aborted)setInfoLoading(false)});
  return()=>c.abort();
 },[apiKey,revision]);
 if(!info||!info.oui)return <section className="panel settings system-info-panel"><h2>About &amp; Vendor Database</h2><p role="status">{infoLoading?'Loading system information…':'System information unavailable.'}</p></section>;
 return <section className="panel settings system-info-panel"><h2>About & Vendor Database</h2><dl><dt>Version</dt><dd>{info.version}</dd><dt>Build SHA</dt><dd>{info.build_sha}</dd><dt>Deployment Profile</dt><dd>{info.deployment_profile} ({info.site_name})</dd><dt>IEEE OUI Database</dt><dd>{info.oui.available?`Loaded (${info.oui.record_count} records, updated ${info.oui.updated_at??'unknown'})`:info.oui.error??'Unavailable'}</dd></dl></section>;
}
function InventoryExport({apiKey,query,status,vendor,category,site}:{apiKey:string;query:string;status:string;vendor:string;category:string;site:string}){
 const [busy,setBusy]=useState(false);
 const [problem,setProblem]=useState('');
 async function download(format:'csv'|'json'){
  if(busy)return;setBusy(true);setProblem('');
  const params=new URLSearchParams({format});
  if(query.trim())params.set('q',query.trim());
  if(status!=='all')params.set('status',status);
  if(vendor!=='all')params.set('vendor',vendor);
  if(category!=='all')params.set('category',category);
  if(site!=='all')params.set('site',site);
  try{
   const response=await fetch('/api/devices/export?'+params,{signal:AbortSignal.timeout(30000),cache:'no-store',headers:apiKey?{'X-API-Key':apiKey}:{}});
   if(!response.ok)throw Error(response.status===413?'Export exceeds 10000 devices. Narrow the filters.':'Export failed ('+response.status+')');
   const url=URL.createObjectURL(await response.blob());
   const a=document.createElement('a');a.href=url;a.download='infrapulse-devices.'+format;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){setProblem(e instanceof Error?e.message:'Export failed')}finally{setBusy(false)}
 }
 return <div className="inventory-export"><div className="inventory-export-copy"><strong>Export matching devices</strong><small>All pages, up to 10,000 records</small></div><div className="inventory-export-actions"><button type="button" disabled={busy} onClick={()=>void download('csv')}><Download size={15}/>Export CSV</button><button type="button" disabled={busy} onClick={()=>void download('json')}><Download size={15}/>Export JSON</button></div>{problem&&<p className="inventory-export-error" role="alert">{problem}</p>}</div>
}
type RecordRow=Record<string,unknown>;
function Workspace({page,apiKey,devices,revision,initialDeviceId,scanId,scanStatus,submitting,scanError,uncertain,submitScan,retryStatus,clearScan,acknowledge,monitoringTab,setMonitoringTab}:{page:Page;apiKey:string;devices:Device[];revision:number;initialDeviceId:string;scanId:string;scanStatus:RecordRow|null;submitting:boolean;scanError:string;uncertain:boolean;submitScan:(network:string,interfaceIp:string,workers:number,resolveDns:boolean)=>Promise<void>;retryStatus:()=>void;clearScan:()=>void;acknowledge:()=>void;monitoringTab:'policies'|'sla';setMonitoringTab:(t:'policies'|'sla')=>void}){
 const [rows,setRows]=useState<RecordRow[]>([]);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [network,setNetwork]=useState('');
 const [workers,setWorkers]=useState(8);
 const [resolveDns,setResolveDns]=useState(false);
 const [authorized,setAuthorized]=useState(false);
 const [interfaceIp,setInterfaceIp]=useState('');
 const [deviceId,setDeviceId]=useState(initialDeviceId);
 const [resultId,setResultId]=useState('');
 const [results,setResults]=useState<{scanned_hosts:number;online_devices:number;devices:RecordRow[]}|null>(null);
 const [resultError,setResultError]=useState('');
 const [resultBusy,setResultBusy]=useState(false);
 const [incidentFilter,setIncidentFilter]=useState('all');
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
  const c=new AbortController();setChecks([]);setCheckError('');setCheckBusy(false);if(!deviceId)return;
  setCheckBusy(true);request<{checks:RecordRow[]}>('/api/devices/'+encodeURIComponent(deviceId)+'/health?limit=50',apiKey,c.signal).then(x=>{if(!c.signal.aborted)setChecks(x.checks)}).catch(e=>{if(!c.signal.aborted)setCheckError(e.message)}).finally(()=>{if(!c.signal.aborted)setCheckBusy(false)});return()=>c.abort();
 },[deviceId,apiKey,revision]);
 useEffect(()=>{
  const c=new AbortController();setResults(null);setResultError('');setResultBusy(false);
  if(!resultId)return;
  setResultBusy(true);
  request<{scanned_hosts:number;online_devices:number;devices:RecordRow[]}>('/api/scans/'+encodeURIComponent(resultId)+'/results',apiKey,c.signal).then(x=>{if(!c.signal.aborted)setResults(x)}).catch(e=>{if(!c.signal.aborted)setResultError(e.message)}).finally(()=>{if(!c.signal.aborted)setResultBusy(false)});
  return()=>c.abort();
 },[resultId,apiKey,revision]);
 async function startScan(e:React.FormEvent){e.preventDefault();if(!authorized||submitting||scanId||uncertain)return;setAuthorized(false);await submitScan(network,interfaceIp,workers,resolveDns);}
 const columns:Record<string,string[]>={Discovery:['name','ip','network','description'],History:['network','status','scanned_hosts','online_devices','created_at'],Monitoring:['name','device_id','protocol','port','enabled','status'],Incidents:['kind','device_id','service_id','status','reason','started_at','resolved_at','duration_seconds']};
 const cell=(v:unknown)=>v===null||v===undefined?'-':typeof v==='object'?JSON.stringify(v):String(v);
 const table=(items:RecordRow[],fields:string[])=><div className="table-scroll"><table><thead><tr>{fields.map(f=><th key={f}>{f.replaceAll('_',' ')}</th>)}</tr></thead><tbody>{items.map((r,i)=><tr key={i}>{fields.map(f=><td key={f}>{cell(r[f])}</td>)}</tr>)}</tbody></table></div>;
 const recordsPanel=<section className="panel workspace-table"><h2>{page==='Discovery'?'Server interfaces':page==='Monitoring'?'Configured services':page==='History'?'Scan history':'Recorded incidents'}</h2><p>Loaded records: {rows.length}{page!=='Discovery'?' (up to 100 per category)':''}</p>{busy?<p role="status">Loading...</p>:problem&&rows.length===0?<p>Records unavailable.</p>:rows.length?<>{table(page==='Incidents'?rows.filter(r=>incidentFilter==='all'||r.status===incidentFilter):rows,columns[page])}{page==='History'&&rows.filter(r=>r.status==='completed'&&typeof r.id==='string').map(r=><button className="detail-action" key={String(r.id)} onClick={()=>setResultId(String(r.id))}>View results: {String(r.network)} / {String(r.id)}</button>)}</>:<p className="empty">No records available.</p>}</section>;
 return <section className="workspace-stack"><div className="hero"><span className="eyebrow">INFRASTRUCTURE / {page.toUpperCase()}</span><h1>{page}</h1><p>{page==='Discovery'?'Discover devices from the backend network.':page==='Monitoring'?'Service status and recorded device checks.':page==='Incidents'?'Device and service incident history.':'Recorded network scans.'}</p></div>
 {page==='Discovery'&&<div className="discovery-grid"><form className="panel settings" onSubmit={startScan}><h2>Network discovery</h2><p>Only scan networks you are authorized to administer. Scans execute on the server, not in this browser.</p><label>IPv4 CIDR<input required placeholder="127.0.0.1/32" value={network} onChange={e=>{setNetwork(e.target.value);setAuthorized(false)}}/></label><label>Server interface<select aria-label="Server interface" value={interfaceIp} onChange={e=>{setInterfaceIp(e.target.value);setAuthorized(false)}}><option value="">Automatic selection</option>{interfaceIp&&!rows.some(r=>r.ip===interfaceIp)&&<option value={interfaceIp}>{interfaceIp} (saved; not currently listed)</option>}{rows.filter(r=>typeof r.ip==='string'&&r.ip).map((r,i)=><option key={i} value={String(r.ip)}>{String(r.name??'Interface')} / {String(r.ip)}</option>)}</select></label><label>Workers<input type="number" min={1} max={16} required value={workers} onChange={e=>{setWorkers(Number(e.target.value));setAuthorized(false)}}/></label><label className="consent"><input type="checkbox" checked={resolveDns} onChange={e=>{setResolveDns(e.target.checked);setAuthorized(false)}}/>Resolve DNS names</label><label className="consent"><input type="checkbox" checked={authorized} onChange={e=>setAuthorized(e.target.checked)}/>I am authorized to scan this network.</label><button disabled={!authorized||submitting||!!scanId||uncertain} type="submit">{submitting?'Submitting...':'Start scan'}</button>{scanError&&<p role="alert">{scanError}</p>}{uncertain&&<button type="button" onClick={()=>{setAuthorized(false);acknowledge()}}>I checked History; allow another request</button>}{scanId&&<div className="scan-state"><p>Scan ID: {scanId}</p><p>Status: {cell(scanStatus?.status??'waiting')}</p>{scanError&&<button type="button" onClick={retryStatus}>Retry status</button>}{scanStatus&&<p>Scanned hosts: {cell(scanStatus.scanned_hosts??scanStatus.progress)}</p>}{scanStatus?.status==='completed'&&<button type="button" onClick={()=>setResultId(scanId)}>View scan results</button>}{['completed','failed','cancelled'].includes(String(scanStatus?.status))&&<button type="button" onClick={()=>{setAuthorized(false);clearScan()}}>New scan</button>}</div>}</form>
 <NetworkProfiles apiKey={apiKey} onUse={p=>{setNetwork(p.network);setInterfaceIp(p.interface_ip??'');setWorkers(p.workers);setResolveDns(p.resolve_dns);setAuthorized(false)}}/></div>}
 {problem&&<p role="alert" className="notice">{problem}</p>}
 {resultId&&<section className="panel workspace-table"><div className="panel-head"><h2>Scan results</h2><button onClick={()=>setResultId('')}>Close results</button></div><p>Scan {resultId}</p>{resultBusy?<p role="status">Loading results...</p>:resultError?<p role="alert">{resultError}</p>:results?<><p>Scanned hosts: {results.scanned_hosts} / Online: {results.online_devices}</p>{results.devices.length?table(results.devices,['ip','mac','hostname','vendor','status','latency_ms']):<p>No online devices found.</p>}</>:null}</section>}
 {page==='Incidents'&&<div className="panel inventory-tools"><label>Incident status<select aria-label="Filter incidents" value={incidentFilter} onChange={e=>setIncidentFilter(e.target.value)}><option value="all">All incidents</option><option value="open">Open</option><option value="resolved">Resolved</option></select></label><span>Open: {rows.filter(r=>r.status==='open').length} / Resolved: {rows.filter(r=>r.status==='resolved').length} (loaded)</span></div>}
 {page!=='Monitoring'&&recordsPanel}
 {page==='Monitoring'&&<div className="panel operator-tabs"><button type="button" className={monitoringTab==='policies'?'active':''} aria-pressed={monitoringTab==='policies'} onClick={()=>setMonitoringTab('policies')}>Policies &amp; Health</button><button type="button" className={monitoringTab==='sla'?'active':''} aria-pressed={monitoringTab==='sla'} onClick={()=>setMonitoringTab('sla')}>SLA &amp; Availability</button></div>}
 {page==='Monitoring'&&monitoringTab==='sla'&&<SlaAnalyticsPanel apiKey={apiKey} revision={revision}/>}
 {page==='Monitoring'&&monitoringTab==='policies'&&<MonitoringPoliciesPanel apiKey={apiKey} revision={revision}/>}
 {page==='Monitoring'&&monitoringTab==='policies'&&<MonitoringConfig apiKey={apiKey} revision={revision}/>}
 {page==='Monitoring'&&monitoringTab==='policies'&&<section className="panel workspace-table"><h2>Device health history</h2><label>Device <select aria-label="Device for health history" value={deviceId} onChange={e=>setDeviceId(e.target.value)}><option value="">Select a loaded device</option>{devices.map(d=><option key={d.id} value={d.id}>{d.hostname??d.ip_address}</option>)}</select></label>{checkError?<p role="alert">{checkError}</p>:checkBusy?<p>Loading...</p>:checks.length?<><HealthSummary checks={checks}/>{table(checks,['status','latency_ms','latency_upper_bound_ms','checked_at','error'])}</>:<p className="empty">{deviceId?'No recorded checks.':'Choose a device to view recorded checks.'}</p>}</section>}{page==='Monitoring'&&monitoringTab==='policies'&&recordsPanel}</section>
}
type MonitoringSettings={enabled:boolean;interval_seconds:number;workers:number;device_failure_threshold:number;service_failure_threshold:number;scheduler_running:boolean;configuration_source:string;network_policy_enabled:boolean;telegram_enabled:boolean};
function MonitoringConfig({apiKey,revision}:{apiKey:string;revision:number}){
 const [config,setConfig]=useState<MonitoringSettings|null>(null);
 const [problem,setProblem]=useState('');
 useEffect(()=>{
  const c=new AbortController();setConfig(null);setProblem('');
  request<MonitoringSettings>('/api/monitoring/config',apiKey,c.signal).then(x=>{if(!c.signal.aborted)setConfig(x)}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)});
  return()=>c.abort()
 },[apiKey,revision]);
 return <section className="panel settings monitoring-config-panel"><h2>Monitoring configuration</h2>{problem?<p>Configuration unavailable: {problem}</p>:config?<><dl>{Object.entries({'Monitoring':config.enabled?'Enabled':'Disabled','Scheduler':config.scheduler_running?'Running':'Stopped','Interval':config.interval_seconds+' seconds','Workers':config.workers,'Device failure threshold':config.device_failure_threshold,'Service failure threshold':config.service_failure_threshold,'Network policy':config.network_policy_enabled?'Enabled':'Disabled','Telegram notifications':config.telegram_enabled?'Enabled':'Disabled'}).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl><p>Managed by deployment environment. Changes require an authorized configuration update and restart.</p></>:<p>Loading configuration...</p>}</section>
}
type ProfileInput={name:string;network:string;interface_ip:string|null;description:string|null;workers:number;resolve_dns:boolean};
type NetworkProfile=ProfileInput&{id:number};
const blankProfile=():ProfileInput=>({name:'',network:'',interface_ip:null,description:null,workers:8,resolve_dns:false});
function NetworkProfiles({apiKey,onUse}:{apiKey:string;onUse:(p:NetworkProfile)=>void}){
 const [rows,setRows]=useState<NetworkProfile[]>([]);
 const [total,setTotal]=useState(0);
 const [offset,setOffset]=useState(0);
 const [revision,setRevision]=useState(0);
 const [draft,setDraft]=useState<ProfileInput>(blankProfile);
 const [editing,setEditing]=useState<number|null>(null);
 const [expanded,setExpanded]=useState(false);
 const [busy,setBusy]=useState(false);
 const [problem,setProblem]=useState('');
 const [confirmDelete,setConfirmDelete]=useState<number|null>(null);
 useEffect(()=>{
  if(!expanded)return;
  const c=new AbortController();
  request<{total:number;profiles:NetworkProfile[]}>('/api/network-profiles?limit=20&offset='+offset,apiKey,c.signal).then(x=>{if(!c.signal.aborted){setRows(x.profiles);setTotal(x.total)}}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)});
  return()=>c.abort();
 },[expanded,apiKey,revision,offset]);
 async function mutate(method:string,id:number|null){
  if(busy)return;setBusy(true);setProblem('');
  try{
   const response=await fetch('/api/network-profiles'+(id===null?'':'/'+id),{method,signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json',...(apiKey?{'X-API-Key':apiKey}:{})},...(method==='DELETE'?{}:{body:JSON.stringify(draft)})});
   if(!response.ok)throw Error('Profile request rejected ('+response.status+')');
   setEditing(null);setDraft(blankProfile());setConfirmDelete(null);setOffset(0);setRevision(n=>n+1);
  }catch(e){setProblem(e instanceof Error&&e.message.startsWith('Profile request')?e.message:'Request outcome unknown. Refresh profiles before retrying.');setRevision(n=>n+1)}
  finally{setBusy(false)}
 }
 return <section className="panel settings"><h2>Network profiles</h2><button onClick={()=>setExpanded(!expanded)}>{expanded?'Hide profiles':'Manage profiles'}</button>{expanded&&<>
 <p>Saved settings only. Applying a profile does not start a scan.</p>
 {problem&&<p role="alert">{problem}</p>}
 {rows.map(p=><article className="audit-entry" key={p.id}><strong>{p.name}</strong><p>{p.network} / {p.workers} workers</p><div className="actions"><button disabled={busy} onClick={()=>onUse(p)}>Use {p.name}</button><button disabled={busy} onClick={()=>{setEditing(p.id);setDraft({name:p.name,network:p.network,interface_ip:p.interface_ip,description:p.description,workers:p.workers,resolve_dns:p.resolve_dns})}}>Edit {p.name}</button><button disabled={busy} onClick={()=>setConfirmDelete(p.id)}>Delete {p.name}</button>{confirmDelete===p.id&&<><button disabled={busy} onClick={()=>void mutate('DELETE',p.id)}>Confirm delete</button><button onClick={()=>setConfirmDelete(null)}>Cancel deletion</button></>}</div></article>)}
 <div className="actions"><button disabled={offset===0||busy} onClick={()=>setOffset(n=>n-20)}>Previous profiles</button><button disabled={offset+20>=total||busy} onClick={()=>setOffset(n=>n+20)}>Next profiles</button><span>{total} profiles</span></div>
 <form onSubmit={e=>{e.preventDefault();void mutate(editing===null?'POST':'PUT',editing)}}><h3>{editing===null?'New profile':'Edit profile'}</h3>
 <label>Profile name<input required maxLength={120} value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
 <label>Profile CIDR<input required maxLength={32} value={draft.network} onChange={e=>setDraft({...draft,network:e.target.value})}/></label>
 <label>Profile interface IP<input maxLength={15} value={draft.interface_ip??''} onChange={e=>setDraft({...draft,interface_ip:e.target.value||null})}/></label>
 <label>Profile description<input maxLength={2000} value={draft.description??''} onChange={e=>setDraft({...draft,description:e.target.value||null})}/></label>
 <label>Profile workers<input type="number" min={1} max={16} required value={draft.workers} onChange={e=>setDraft({...draft,workers:Number(e.target.value)})}/></label>
 <label className="consent"><input type="checkbox" checked={draft.resolve_dns} onChange={e=>setDraft({...draft,resolve_dns:e.target.checked})}/>Profile DNS resolution</label>
 <div className="actions"><button disabled={busy} type="submit">Save profile</button><button type="button" disabled={busy} onClick={()=>{setDraft(blankProfile());setEditing(null)}}>Clear profile form</button></div></form></>}</section>
}
const metadataFields=[
 ['display_name','Display name',255],['category','Category',80],
 ['site','Site',120],['location','Location',255],['floor','Floor',40],['zone','Zone',120],
 ['asset_tag','Asset tag',120],['notes','Notes',4000],
] as const;
function DeviceEditor({device,apiKey,onSaved}:{device:Device;apiKey:string;onSaved:(d:Device)=>void}){
 const initial=()=>Object.fromEntries(metadataFields.map(([name])=>[name,device[name]??''])) as Record<keyof Metadata,string>;
 const [editing,setEditing]=useState(false);
 const [draft,setDraft]=useState(initial);
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState('');
 const [problem,setProblem]=useState('');
 const abortRef=useRef<AbortController|null>(null);
 const contextRef=useRef({deviceId:device.id,apiKey});
 useEffect(()=>{
  contextRef.current={deviceId:device.id,apiKey};
  // Client-side abort prevents stale UI updates; it does not guarantee rollback of an in-flight server transaction.
  abortRef.current?.abort();
  abortRef.current=null;
  setEditing(false);setBusy(false);setProblem('');setMessage('');
  setDraft(Object.fromEntries(metadataFields.map(([name])=>[name,device[name]??''])) as Record<keyof Metadata,string>);
  return()=>{abortRef.current?.abort();abortRef.current=null};
 },[device.id,apiKey]);
 async function save(e:React.FormEvent){
  e.preventDefault();if(busy)return;
  const controller=new AbortController();
  const targetId=device.id;
  const targetKey=apiKey;
  abortRef.current?.abort();
  abortRef.current=controller;
  setBusy(true);setProblem('');setMessage('');
  try{
   const payload=Object.fromEntries(metadataFields.filter(([name])=>draft[name]!== (device[name]??'')).map(([name])=>[name,draft[name].trim()||null]));
   const response=await fetch('/api/devices/'+targetId,{method:'PATCH',signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]),headers:{'Content-Type':'application/json',...(targetKey?{'X-API-Key':targetKey}:{})},body:JSON.stringify(payload)});
   if(controller.signal.aborted||contextRef.current.deviceId!==targetId||contextRef.current.apiKey!==targetKey)return;
   if(!response.ok)throw Error('Save rejected ('+response.status+'). Reload device before retrying.');
   const updated=await response.json() as Device;
   if(controller.signal.aborted||contextRef.current.deviceId!==targetId||contextRef.current.apiKey!==targetKey)return;
   if(updated.id!==targetId)throw Error('Unexpected response; refresh inventory before retrying.');
   onSaved(updated);setEditing(false);setMessage('Inventory metadata saved.');
  }catch(e){
   if(controller.signal.aborted||contextRef.current.deviceId!==targetId||contextRef.current.apiKey!==targetKey)return;
   setProblem(e instanceof Error&&e.message.startsWith('Save rejected')?e.message:'Save outcome unavailable. Refresh inventory before retrying.');
  }
  finally{
   if(abortRef.current===controller)abortRef.current=null;
   if(!controller.signal.aborted&&contextRef.current.deviceId===targetId&&contextRef.current.apiKey===targetKey)setBusy(false);
  }
 }
 return <div className="device-editor"><h3>Inventory metadata</h3>{editing?<form onSubmit={save}>{metadataFields.map(([name,label,max])=><label key={name}>{label}{name==='notes'?<textarea maxLength={max} value={draft[name]} disabled={busy} onChange={e=>setDraft(old=>({...old,[name]:e.target.value}))}/>:<input maxLength={max} value={draft[name]} disabled={busy} onChange={e=>setDraft(old=>({...old,[name]:e.target.value}))}/>}</label>)}<div className="actions"><button type="submit" disabled={busy||!!problem}>{busy?'Saving...':'Save metadata'}</button><button type="button" disabled={busy} onClick={()=>{setEditing(false);setProblem('')}}>Cancel edit</button></div>{problem&&<p role="alert">{problem}</p>}</form>:<><dl>{metadataFields.map(([name,label])=><React.Fragment key={name}><dt>{label}</dt><dd>{device[name]||'Not set'}</dd></React.Fragment>)}</dl><button className="detail-action" onClick={()=>{setDraft(initial());setMessage('');setProblem('');setEditing(true)}}>Edit metadata</button></>}{message&&<p role="status">{message}</p>}</div>
}
type AuditEntry={id:number;action:string;created_at:string;changes:Record<string,{before:string|null;after:string|null}>};
function DeviceAuditHistory({deviceId,apiKey,revision}:{deviceId:number;apiKey:string;revision:number}){
 const [open,setOpen]=useState(false);
 const [offset,setOffset]=useState(0);
 const [result,setResult]=useState<{total:number;entries:AuditEntry[]}|null>(null);
 const [busy,setBusy]=useState(false);
 const [problem,setProblem]=useState('');
 const [retry,setRetry]=useState(0);
 const limit=10;
 useEffect(()=>{
  if(!open)return;
  const c=new AbortController();setBusy(true);setProblem('');setResult(null);
  request<{total:number;entries:AuditEntry[]}>('/api/devices/'+deviceId+'/audit?limit='+limit+'&offset='+offset,apiKey,c.signal)
  .then(x=>{if(!c.signal.aborted)setResult(x)})
  .catch(e=>{if(!c.signal.aborted)setProblem(e.message)})
  .finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[open,deviceId,apiKey,offset,revision,retry]);
 return <section className="device-audit"><h3>Change history</h3><button className="detail-action" aria-expanded={open} onClick={()=>{setOffset(0);setOpen(!open)}}>{open?'Hide change history':'Show change history'}</button>
 {open&&<div>{busy&&<p role="status">Loading change history...</p>}{problem&&<div><p role="alert">{problem}</p><button className="detail-action" onClick={()=>setRetry(n=>n+1)}>Retry history</button></div>}
 {result&&<><p>{result.total} recorded changes</p>{result.entries.length===0&&<p>No metadata changes recorded.</p>}{result.entries.map(entry=><article className="audit-entry" key={entry.id}><strong>Metadata updated</strong><small>{new Date(entry.created_at).toLocaleString()}</small>{Object.entries(entry.changes).map(([field,change])=><div className="audit-change" key={field}><strong>{metadataFields.find(([name])=>name===field)?.[1]??field}</strong><span>Before: {change.before??'Not set'}</span><span>After: {change.after??'Not set'}</span></div>)}</article>)}{result.total>limit&&<div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous changes</button><button disabled={offset+limit>=result.total} onClick={()=>setOffset(n=>n+limit)}>Next changes</button></div>}<p className="muted">Metadata changes only. Individual operators are not identified.</p></>}
 </div>}</section>
}

const eventTypes=['DEVICE_DISCOVERED','DEVICE_ONLINE','DEVICE_OFFLINE','IP_CHANGED','MAC_DISCOVERED','HOSTNAME_CHANGED','VENDOR_CHANGED','IP_CONFLICT'] as const;
type NetworkEvent={id:number;device_id:number;device_uid:string;event_type:string;source:string;details:Record<string,unknown>;created_at:string};
type IpEntry={id:number;ip_address:string;mac_address:string|null;is_current:boolean;first_seen:string;last_seen:string};
function EventTimeline({apiKey,revision,deviceId}:{apiKey:string;revision:number;deviceId?:number}){
 const [filter,setFilter]=useState('');
 const [offset,setOffset]=useState(0);
 const [result,setResult]=useState<{total:number;events:NetworkEvent[]}|null>(null);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [retry,setRetry]=useState(0);
 const limit=20;
 useEffect(()=>{
  const c=new AbortController();setBusy(true);setResult(null);setProblem('');
  const params=new URLSearchParams({limit:String(limit),offset:String(offset)});
  if(filter)params.set('event_type',filter);
  request<{total:number;events:NetworkEvent[]}>((deviceId===undefined?'/api/events':'/api/devices/'+deviceId+'/events')+'?'+params,apiKey,c.signal)
  .then(x=>{if(!c.signal.aborted)setResult(x)}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)}).finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,deviceId,filter,offset,retry]);
 return <section className={deviceId===undefined?'panel workspace-table':'device-audit'} aria-label="Network events"><h2>Network events</h2><label>Event type<select aria-label="Filter event type" value={filter} onChange={e=>{setFilter(e.target.value);setOffset(0)}}><option value="">All events</option>{eventTypes.map(type=><option key={type} value={type}>{type.replaceAll('_',' ')}</option>)}</select></label>
 {busy&&<p role="status">Loading events...</p>}{problem&&<div><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry events</button></div>}
 {result&&<><p>{result.total} recorded events</p>{result.events.length===0&&<p>No events on this page.</p>}{result.events.map(event=><article className="audit-entry" key={event.id}><strong className={event.event_type==='DEVICE_OFFLINE'||event.event_type==='IP_CONFLICT'?'red':event.event_type==='DEVICE_ONLINE'?'green':''}>{event.event_type.replaceAll('_',' ')}</strong><small>{new Date(event.created_at).toLocaleString()} / {event.source} / Device #{event.device_id}</small>{Object.entries(event.details).map(([field,value])=><div key={field} className="audit-change"><strong>{field.replaceAll('_',' ')}</strong><span>{value===null?'Not set':typeof value==='object'?JSON.stringify(value):String(value)}</span></div>)}</article>)}<div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous events</button><button disabled={offset+limit>=result.total} onClick={()=>setOffset(n=>n+limit)}>Next events</button></div></>}
 </section>
}
function DeviceNetworkHistory({deviceId,apiKey,revision}:{deviceId:number;apiKey:string;revision:number}){
 const [open,setOpen]=useState(false);
 const [offset,setOffset]=useState(0);
 const [result,setResult]=useState<{total:number;entries:IpEntry[]}|null>(null);
 const [problem,setProblem]=useState('');
 const [busy,setBusy]=useState(false);
 const [retry,setRetry]=useState(0);
 const limit=10;
 useEffect(()=>{
  if(!open)return;
  const c=new AbortController();setResult(null);setProblem('');setBusy(true);
  request<{total:number;entries:IpEntry[]}>('/api/devices/'+deviceId+'/ip-history?limit='+limit+'&offset='+offset,apiKey,c.signal)
  .then(x=>{if(!c.signal.aborted)setResult(x)}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)}).finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[open,deviceId,apiKey,revision,offset,retry]);
 return <section className="device-audit"><h3>Network history</h3><button className="detail-action" aria-expanded={open} onClick={()=>{setOffset(0);setOpen(v=>!v)}}>{open?'Hide network history':'Show network history'}</button>{open&&<><h3>IP history</h3>{busy&&<p role="status">Loading IP history...</p>}{problem&&<div><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry IP history</button></div>}{result&&<><p>{result.total} IP records</p>{result.entries.map(entry=><article className="audit-entry" key={entry.id}><strong>{entry.ip_address} {entry.is_current?'(current)':''}</strong><small>{entry.mac_address??'Unknown MAC'}</small><small>First seen: {new Date(entry.first_seen).toLocaleString()}</small><small>Last seen: {new Date(entry.last_seen).toLocaleString()}</small></article>)}<div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous IP records</button><button disabled={offset+limit>=result.total} onClick={()=>setOffset(n=>n+limit)}>Next IP records</button></div></>}<EventTimeline deviceId={deviceId} apiKey={apiKey} revision={revision}/></>}</section>
}


type Conflict={id:number;ip_address:string;observed_macs:string[];device_ids:number[];status:string;detected_at:string;last_seen_at:string};
function ConflictCenter({apiKey,revision}:{apiKey:string;revision:number}){
 const [status,setStatus]=useState('open');
 const [offset,setOffset]=useState(0);
 const [result,setResult]=useState<{total:number;conflicts:Conflict[]}|null>(null);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [retry,setRetry]=useState(0);
 const limit=20;
 useEffect(()=>{
  const c=new AbortController();setBusy(true);setResult(null);setProblem('');
  const params=new URLSearchParams({status,limit:String(limit),offset:String(offset)});
  request<{total:number;conflicts:Conflict[]}>('/api/ip-conflicts?'+params,apiKey,c.signal)
  .then(x=>{if(!c.signal.aborted)setResult(x)}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)}).finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,status,offset,retry]);
 return <section className="panel workspace-table"><h2>Conflict center</h2><label>Status<select aria-label="Filter conflict status" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0)}}><option value="open">Open</option><option value="resolved">Resolved</option></select></label>
 {busy&&<p role="status">Loading conflicts...</p>}{problem&&<div><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry conflicts</button></div>}
 {result&&<><p>{result.total} conflicts</p>{result.conflicts.length===0&&<p>No conflicts on this page.</p>}{result.conflicts.map(c=><article key={c.id} className="audit-entry"><strong className={c.status==='open'?'red':''}>{c.ip_address} / {c.status}</strong><small>Detected: {new Date(c.detected_at).toLocaleString()}</small><small>Last seen: {new Date(c.last_seen_at).toLocaleString()}</small><div className="audit-change"><strong>Observed MAC addresses</strong>{c.observed_macs.map(mac=><span key={mac}>{mac}</span>)}</div><div className="audit-change"><strong>Related devices</strong><span>{c.device_ids.join(', ')}</span></div></article>)}<div className="actions"><button disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-limit))}>Previous conflicts</button><button disabled={offset+limit>=result.total} onClick={()=>setOffset(n=>n+limit)}>Next conflicts</button></div></>}
 <p className="muted">An observation is not proof of device replacement. Investigate before changing inventory.</p></section>
}
type AssetGroup={id:number;name:string;description:string|null;device_count:number};
type AssetReport={total_devices:number;open_ip_conflicts:number;by_status:Record<string,number>;by_category:{category:string;count:number}[];by_site:{site:string;count:number}[];by_group:{id:number;name:string;count:number}[]};
function AssetOverview({apiKey,revision,onChanged}:{apiKey:string;revision:number;onChanged:()=>void}){
 const [data,setData]=useState<{groups:AssetGroup[];report:AssetReport}|null>(null);
 const [busy,setBusy]=useState(true);
 const [problem,setProblem]=useState('');
 const [retry,setRetry]=useState(0);
 useEffect(()=>{
  const c=new AbortController();setData(null);setBusy(true);setProblem('');
  Promise.all([request<{groups:AssetGroup[]}>('/api/groups',apiKey,c.signal),request<AssetReport>('/api/inventory/report',apiKey,c.signal)])
  .then(([groups,report])=>{if(!c.signal.aborted)setData({groups:groups.groups,report})}).catch(e=>{if(!c.signal.aborted)setProblem(e.message)}).finally(()=>{if(!c.signal.aborted)setBusy(false)});
  return()=>c.abort();
 },[apiKey,revision,retry]);
 return <section className="panel workspace-table"><h2>Asset inventory</h2>{busy&&<p role="status">Loading assets...</p>}{problem&&<div><p role="alert">{problem}</p><button onClick={()=>setRetry(n=>n+1)}>Retry assets</button></div>}
 {data&&<><p>{data.report.total_devices} devices / {data.report.open_ip_conflicts} open IP conflicts</p><h3>Sites</h3>{data.report.by_site.map((row,i)=><div className="audit-entry" key={i}>{row.site}: {row.count}</div>)}<h3>Categories</h3>{data.report.by_category.map((row,i)=><div className="audit-entry" key={i}>{row.category}: {row.count}</div>)}<h3>Device groups</h3>{data.groups.length===0&&<p>No groups yet.</p>}{data.groups.map(group=><article key={group.id} className="audit-entry"><strong>{group.name}</strong><small>{group.description??'No description'}</small><span>{group.device_count} devices</span></article>)}</>}<AssetOperations key={apiKey} apiKey={apiKey} groups={data?.groups??[]} onChanged={onChanged}/></section>
}


function AssetOperations({apiKey,groups,onChanged}:{apiKey:string;groups:AssetGroup[];onChanged:()=>void}){
 const [name,setName]=useState('');
 const [description,setDescription]=useState('');
 const [ids,setIds]=useState('');
 const [group,setGroup]=useState('');
 const [addTags,setAddTags]=useState('');
 const [removeTags,setRemoveTags]=useState('');
 const [site,setSite]=useState('');
 const [location,setLocation]=useState('');
 const [floor,setFloor]=useState('');
 const [zone,setZone]=useState('');
 const [category,setCategory]=useState('');
 const [confirmed,setConfirmed]=useState(false);
 const [busy,setBusy]=useState(false);
 const [problem,setProblem]=useState('');
 const [message,setMessage]=useState('');
 const controller=useRef<AbortController|null>(null);
 useEffect(()=>()=>{controller.current?.abort()},[apiKey]);
 async function mutate(path:string,payload:Record<string,unknown>,success:string){
  if(controller.current)return;
  const c=new AbortController();controller.current=c;setBusy(true);setProblem('');setMessage('');
  try{
   const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json',...(apiKey?{'X-API-Key':apiKey}:{})},body:JSON.stringify(payload),signal:AbortSignal.any([c.signal,AbortSignal.timeout(15000)])});
   if(c.signal.aborted)return;
   if(!response.ok){setProblem('Request failed ('+response.status+'). Refresh assets before retrying.');return}
   setMessage(success);setConfirmed(false);onChanged();
  }catch{if(!c.signal.aborted)setProblem('Outcome unknown. Refresh assets before retrying.')}
  finally{if(controller.current===c)controller.current=null;if(!c.signal.aborted)setBusy(false)}
 }
 function create(e:React.FormEvent){
  e.preventDefault();if(!name.trim())return;
  void mutate('/api/groups',{name:name.trim(),description:description.trim()||null},'Group created.');
 }
 function bulk(e:React.FormEvent){
  e.preventDefault();if(!confirmed||busy)return;
  const tokens=ids.trim().split(/[\s,]+/);
  const deviceIds=[...new Set(tokens.map(Number))];
  if(tokens.some(t=>!/^\d+$/.test(t))||deviceIds.some(n=>!Number.isSafeInteger(n)||n<1||n>2147483647)||deviceIds.length>500){setProblem('Enter 1–500 valid device IDs.');return}
  const tags=(value:string)=>[...new Set(value.split(',').map(t=>t.trim()).filter(Boolean))];
  const add=tags(addTags),remove=tags(removeTags);
  if(add.length>20||remove.length>20||[...add,...remove].some(t=>t.length>64)||add.some(t=>remove.includes(t))){setProblem('Use at most 20 tags per action, 64 characters each, without overlap.');return}
  const payload:Record<string,unknown>={confirm:true,device_ids:deviceIds};
  if(group)payload.group_id=Number(group);
  if(add.length)payload.add_tags=add;
  if(remove.length)payload.remove_tags=remove;
  for(const [field,value] of Object.entries({site,location,floor,zone,category}))if(value.trim())payload[field]=value.trim();
  if(Object.keys(payload).length===2){setProblem('Choose at least one change.');return}
  void mutate('/api/devices/bulk',payload,'Device changes saved.');
 }
 return <div className="device-editor"><h3>Create device group</h3><form onSubmit={create}><fieldset disabled={busy}><label>Group name<input required maxLength={80} value={name} onChange={e=>setName(e.target.value)}/></label><label>Description<input maxLength={500} value={description} onChange={e=>setDescription(e.target.value)}/></label><button type="submit" className="detail-action" disabled={!name.trim()}>Create group</button></fieldset></form>
 <h3>Bulk device operations</h3><form onSubmit={bulk}><fieldset disabled={busy} onChange={()=>setConfirmed(false)}><label>Device IDs<input required maxLength={6000} placeholder="1, 2, 3" value={ids} onChange={e=>setIds(e.target.value)}/></label><label>Assign group<select value={group} onChange={e=>setGroup(e.target.value)}><option value="">No change</option>{groups.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label><label>Add tags<input value={addTags} onChange={e=>setAddTags(e.target.value)} placeholder="critical, switch"/></label><label>Remove tags<input value={removeTags} onChange={e=>setRemoveTags(e.target.value)}/></label>
 {([{label:'Bulk site',value:site,set:setSite,max:120},{label:'Bulk location',value:location,set:setLocation,max:255},{label:'Bulk floor',value:floor,set:setFloor,max:40},{label:'Bulk zone',value:zone,set:setZone,max:120},{label:'Bulk category',value:category,set:setCategory,max:80}]).map(f=><label key={f.label}>{f.label}<input maxLength={f.max} value={f.value} onChange={e=>f.set(e.target.value)}/></label>)}
 <p>Blank fields leave existing values unchanged. Verify device IDs before applying.</p></fieldset><label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/> Confirm changes to the specified devices</label><button type="submit" className="detail-action" disabled={!confirmed||busy}>Apply bulk changes</button></form>
 {busy&&<p role="status">Saving...</p>}{message&&<p role="status">{message}</p>}{problem&&<p role="alert">{problem}</p>}</div>
}

function HealthSummary({checks}:{checks:RecordRow[]}){
 const online=checks.filter(r=>r.status==='online').length;
 const points=[...checks].reverse().map(r=>typeof r.latency_ms==='number'&&Number.isFinite(r.latency_ms)&&r.latency_ms>=0?r.latency_ms:null);
 const values=points.filter((v):v is number=>v!==null);
 const max=Math.max(1,...values);
 return <div className="health-summary"><p>Recorded online checks: {online} / {checks.length} ({(online/checks.length*100).toFixed(1)}%). Not a time-based SLA.</p>{values.length?<><p>Mean measured latency: {(values.reduce((a,b)=>a+b,0)/values.length).toFixed(1)} ms / Maximum: {Math.max(...values).toFixed(1)} ms</p><div role="img" aria-label="Latency per recorded check, oldest to newest" className="latency-bars">{points.map((v,i)=><div key={i} title={v===null?'No measured latency':v+' ms'} style={{height:v===null?'4px':Math.max(4,v/max*100)+'%',background:v===null?'#52525b':'#8dd47e'}}/>)}</div><small>Oldest to newest / grey: no measured latency / bars scaled to maximum</small></>:<p>No measured latency samples.</p>}</div>
}
createRoot(document.getElementById('root')!).render(<App/>);
