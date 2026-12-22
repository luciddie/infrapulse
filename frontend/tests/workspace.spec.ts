import {test,expect} from '@playwright/test';
const device={id:1,ip_address:'192.0.2.17',hostname:'lab-router',vendor:'LabTest',mac_address:null,status:'online',last_seen:'2026-12-01T10:00:00Z'};
test.beforeEach(async({page})=>{
 await page.route('**/api/**',async route=>{
 const url=new URL(route.request().url());
 const path=url.pathname;
 if(path==='/api/devices'&&url.searchParams.get('q')==='nonexistent')return route.fulfill({json:{total:0,devices:[]}});
 const data:Record<string,unknown>={'/api/devices':{total:1,devices:[device]},'/api/interfaces':[{name:'lo',ip:'127.0.0.1',network:'127.0.0.0/8',description:'Loopback'}],'/api/services':{services:[]},'/api/incidents':{incidents:[]},'/api/service-incidents':{incidents:[]},'/api/scans':{scans:[]},'/api/devices/1/health':{checks:[]},'/api/scan':{scan_id:'test-scan'},'/api/scans/test-scan':{status:'completed',scanned_hosts:1}};
 if(path==='/api/devices/550/health')return route.fulfill({json:{checks:[]}});
 if(!(path in data))return route.fulfill({status:404,json:{}});
 await route.fulfill({json:data[path]});
 });
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
});
test('overview, inventory search and inspector',async({page})=>{
 await page.goto('/');await expect(page.getByText('API connected')).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('button',{name:/lab-router/}).click();
 await expect(page.getByRole('region',{name:'Device details'})).toBeVisible();
 await page.getByRole('button',{name:'Close details'}).click();
 await page.getByRole('textbox',{name:'Search all devices'}).fill('nonexistent');
 await expect(page.getByText('No matching devices.')).toBeVisible();
});
test('navigation and authorized scan with intercepted API',async({page})=>{
 await page.goto('/');
 for(const name of ['Monitoring','Incidents','History','Discovery']){
 await page.getByRole('navigation').getByRole('button',{name,exact:true}).click();
 await expect(page.getByRole('heading',{name,exact:true})).toBeVisible();
 }
 await expect(page.getByText('127.0.0.1',{exact:true})).toBeVisible();
 await page.getByPlaceholder('127.0.0.1/32').fill('127.0.0.1/32');
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 const submitted=page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/api/scan'));
 await page.getByRole('button',{name:'Start scan'}).click();
 expect((await submitted).postDataJSON()).toEqual({network:'127.0.0.1/32',resolve_dns:false,workers:8,allow_large_scan:false});
 await expect(page.getByText('Status: completed')).toBeVisible();
});
test('authentication failure and memory-only key',async({page})=>{
 await page.route('**/api/devices?*',r=>r.request().headers()['x-api-key']==='test-key'?r.fulfill({json:{total:1,devices:[device]}}):r.fulfill({status:401,json:{}}));
 await page.goto('/');await expect(page.getByRole('alert')).toContainText('API key required');
 await page.getByRole('navigation').getByRole('button',{name:'Settings'}).click();
 await page.getByLabel('API key',{exact:true}).fill('test-key');
 await page.getByRole('button',{name:'Apply key'}).click();
 await expect(page.getByText('API connected')).toBeVisible();
 expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
 await page.reload();await expect(page.getByRole('alert')).toContainText('API key required');
});
test('mobile layout has no horizontal page overflow',async({page})=>{
 await page.setViewportSize({width:390,height:844});await page.goto('/');
 await expect(page.getByRole('heading',{name:'Network Canvas'})).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test('scan survives navigation and uses selected server interface',async({page})=>{
 let submitted=0;
 let release!:()=>void;
 const gate=new Promise<void>(r=>{release=r});
 await page.route('**/api/scan',async r=>{
  submitted++;
  expect(r.request().postDataJSON()).toEqual({network:'127.0.0.1/32',interface_ip:'127.0.0.1',resolve_dns:false,workers:8,allow_large_scan:false});
  await gate;
  await r.fulfill({json:{scan_id:'test-scan'}});
 });
 await page.goto('/');
 const nav=page.getByRole('navigation');
 await nav.getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByPlaceholder('127.0.0.1/32').fill('127.0.0.1/32');
 await page.getByLabel('Server interface',{exact:true}).selectOption('127.0.0.1');
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 await page.getByRole('button',{name:'Start scan'}).click();
 await nav.getByRole('button',{name:'History',exact:true}).click();
 await nav.getByRole('button',{name:'Discovery',exact:true}).click();
 await expect(page.getByRole('button',{name:'Submitting...'})).toBeDisabled();
 release();
 await expect(page.getByText('Status: completed')).toBeVisible();
 expect(submitted).toBe(1);
});

test('unknown scan outcome requires explicit acknowledgement',async({page})=>{
 await page.route('**/api/scan',r=>r.fulfill({status:502,json:{}}));
 await page.goto('/');
 const nav=page.getByRole('navigation');
 await nav.getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByPlaceholder('127.0.0.1/32').fill('127.0.0.1/32');
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 await page.getByRole('button',{name:'Start scan'}).click();
 await expect(page.getByRole('alert')).toContainText('Scan outcome unknown');
 await nav.getByRole('button',{name:'History',exact:true}).click();
 await nav.getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
 await page.getByRole('button',{name:'I checked History; allow another request'}).click();
 await expect(page.getByRole('checkbox',{name:'I am authorized to scan this network.'})).not.toBeChecked();
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
});


test('server inventory queries paginate beyond 500 records',async({page})=>{
 const many=Array.from({length:550},(_,i)=>({...device,id:i+1,ip_address:'192.0.2.'+(i%250+1),hostname:'lab-device-'+String(i+1).padStart(3,'0')+'-long-hostname-example',status:i%2?'offline':'online'}));
 await page.route('**/api/devices?*',r=>{
  const params=new URL(r.request().url()).searchParams;
  const status=params.get('status'),q=params.get('q')??'';
  const filtered=many.filter(d=>(!status||d.status===status)&&d.hostname.includes(q));
  const offset=Number(params.get('offset')??0),limit=Number(params.get('limit')??100);
  return r.fulfill({json:{total:filtered.length,devices:filtered.slice(offset,offset+limit)}});
 });
 await page.goto('/');
 await expect(page.getByText('API connected')).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await expect(page.getByText('550 matching devices / server-side search')).toBeVisible();
 await page.getByLabel('Devices per page').selectOption('12');
 await expect(page.locator('.device-grid .device')).toHaveCount(12);
 await expect(page.getByText('Page 1 of 46')).toBeVisible();
 const next=page.waitForRequest(r=>new URL(r.url()).searchParams.get('offset')==='12');
 await page.getByRole('button',{name:'Next',exact:true}).click();
 await next;
 await expect(page.getByText('Page 2 of 46')).toBeVisible();
 await page.getByLabel('Filter device status').selectOption('offline');
 await expect(page.getByText('Page 1 of 23')).toBeVisible();
 const sorted=page.waitForRequest(r=>new URL(r.url()).searchParams.get('sort')==='hostname');
 await page.getByLabel('Sort devices').selectOption('hostname');
 await sorted;
 await page.getByRole('textbox',{name:'Search all devices'}).fill('550');
 await expect(page.locator('.device-grid .device')).toHaveCount(1);
 await expect(page.locator('.device-grid .device').first()).toContainText('lab-device-550');
 await page.locator('.device-grid .device').first().click();
 await page.getByRole('button',{name:'View health history'}).click();
 await expect(page.getByLabel('Device for health history')).toHaveValue('550');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
 await page.getByRole('button',{name:'Reset filters'}).click();
 await expect(page.getByLabel('Filter device status')).toHaveValue('all');
});


test('completed scan results show real response fields',async({page})=>{
 await page.route('**/api/scans/test-scan/results',r=>r.fulfill({json:{scan_id:'test-scan',scanned_hosts:2,online_devices:1,devices:[{ip:'192.0.2.18',mac:null,hostname:'scan-lab-host',vendor:null,status:'online',latency_ms:2}]}}));
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByPlaceholder('127.0.0.1/32').fill('127.0.0.1/32');
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 await page.getByRole('button',{name:'Start scan'}).click();
 await page.getByRole('button',{name:'View scan results'}).click();
 await expect(page.getByRole('heading',{name:'Scan results',exact:true})).toBeVisible();
 await expect(page.getByText('Scanned hosts: 2 / Online: 1')).toBeVisible();
 await expect(page.getByRole('cell',{name:'scan-lab-host',exact:true})).toBeVisible();
});

test('device inspector opens recorded health data and latency chart',async({page})=>{
 await page.route('**/api/devices/1/health?*',r=>r.fulfill({json:{checks:[{status:'online',latency_ms:12,checked_at:'2026-12-01T10:01:00Z'},{status:'offline',latency_ms:null,checked_at:'2026-12-01T10:00:00Z'}]}}));
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('button',{name:/lab-router/}).click();
 await page.getByRole('button',{name:'View health history'}).click();
 await expect(page.getByLabel('Device for health history')).toHaveValue('1');
 await expect(page.getByText('Recorded online checks: 1 / 2 (50.0%)',{exact:false})).toBeVisible();
 await expect(page.getByText('Mean measured latency: 12.0 ms',{exact:false})).toBeVisible();
 await expect(page.getByRole('img',{name:'Latency per recorded check, oldest to newest'})).toBeVisible();
});

test('incident filters distinguish open and resolved records',async({page})=>{
 await page.route('**/api/incidents?*',r=>r.fulfill({json:{incidents:[{id:1,device_id:1,status:'open',reason:'lab-open'},{id:2,device_id:1,status:'resolved',reason:'lab-resolved',duration_seconds:60}]}}));
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Incidents',exact:true}).click();
 await expect(page.getByRole('cell',{name:'lab-open'})).toBeVisible();
 await page.getByLabel('Filter incidents').selectOption('resolved');
 await expect(page.getByRole('cell',{name:'lab-resolved'})).toBeVisible();
 await expect(page.getByRole('cell',{name:'lab-open'})).toHaveCount(0);
 await page.getByRole('button',{name:'Reset filters',exact:true}).click();
 await expect(page.getByRole('cell',{name:'lab-open'})).toBeVisible();
 await page.route('**/api/incidents/1/history',r=>r.fulfill({status:503}));
 await page.getByRole('row',{name:/lab-open/}).getByRole('button',{name:'History'}).click();
 await expect(page.getByText('Incident history unavailable.')).toBeVisible();
});


test('operator edits device metadata using PATCH without changing discovery fields',async({page})=>{
 let record={...device,display_name:null as string|null,location:null as string|null,notes:null as string|null};
 await page.route('**/api/devices?*',r=>r.fulfill({json:{total:1,devices:[record]}}));
 await page.route('**/api/devices/1',async r=>{
  expect(r.request().method()).toBe('PATCH');
  expect(r.request().postDataJSON()).toEqual({display_name:'Core router',location:'Server room',notes:'Asset inventory'});
  record={...record,...r.request().postDataJSON()};
  await r.fulfill({json:record});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('button',{name:/lab-router/}).click();
 await page.getByRole('button',{name:'Edit metadata'}).click();
 await page.getByLabel('Display name',{exact:true}).fill('Core router');
 await page.getByLabel('Location',{exact:true}).fill('Server room');
 await page.getByLabel('Notes',{exact:true}).fill('Asset inventory');
 await page.getByRole('button',{name:'Save metadata'}).click();
 await expect(page.getByText('Inventory metadata saved.')).toBeVisible();
 await expect(page.getByRole('heading',{name:'Core router',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'Device details'})).toContainText('lab-router');
 await page.getByRole('button',{name:'Close details'}).click();
 await expect(page.getByRole('button',{name:/Core router/})).toBeVisible();
});


test('device audit history shows before and after values with pagination',async({page})=>{
 await page.route('**/api/devices/1/audit?*',r=>{
  const offset=Number(new URL(r.request().url()).searchParams.get('offset'));
  return r.fulfill({json:{total:11,entries:[{id:11-offset,action:'metadata_updated',created_at:'2026-12-01T10:00:00Z',changes:{location:{before:offset?'Office':'Lab A',after:offset?'Lab A':'Server room'}}}]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('button',{name:/lab-router/}).click();
 await page.getByRole('tab',{name:'History'}).click();
 await page.getByRole('button',{name:'Show change history'}).click();
 await expect(page.getByText('Before: Lab A',{exact:true})).toBeVisible();
 await expect(page.getByText('After: Server room',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Next changes'}).click();
 await expect(page.getByText('Before: Office',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Next changes'})).toBeDisabled();
});


test('saved profile applies discovery settings without starting a scan',async({page})=>{
 const profile={id:1,name:'Lab',network:'127.0.0.1/32',interface_ip:null,description:null,workers:4,resolve_dns:true};
 let scans=0;
 await page.route('**/api/network-profiles?*',r=>r.fulfill({json:{total:1,profiles:[profile]}}));
 await page.route('**/api/scan',r=>{scans++;expect(r.request().postDataJSON()).toEqual({network:profile.network,workers:4,resolve_dns:true,allow_large_scan:false});return r.fulfill({json:{scan_id:'test-scan'}})});
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByRole('button',{name:'Manage profiles'}).click();
 await page.getByRole('button',{name:'Use Lab',exact:true}).click();
 await expect(page.getByPlaceholder('127.0.0.1/32')).toHaveValue(profile.network);
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
 expect(scans).toBe(0);
 await page.getByRole('checkbox',{name:'I am authorized to scan this network.'}).check();
 await page.getByRole('button',{name:'Start scan'}).click();
 await expect(page.getByText('Status: completed')).toBeVisible();
 expect(scans).toBe(1);
});


test('inventory export includes active filters and downloads CSV',async({page})=>{
 await page.route('**/api/devices/facets',r=>r.fulfill({json:{vendors:['MikroTik'],categories:['Router'],sites:['Lab Site']}}));
 await page.route('**/api/devices/export?*',r=>{
  const params=new URL(r.request().url()).searchParams;
  expect(params.get('format')).toBe('csv');
  expect(params.get('status')).toBe('online');
  expect(params.get('q')).toBe('lab');
  expect(params.get('vendor')).toBe('MikroTik');
  expect(params.get('category')).toBe('Router');
  expect(params.get('site')).toBe('Lab Site');
  return r.fulfill({contentType:'text/csv',body:'id,hostname\n1,lab-router\n'});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('textbox',{name:'Search all devices'}).fill('lab');
 await page.getByLabel('Filter device status').selectOption('online');
 await page.getByLabel('Filter device vendor').selectOption('MikroTik');
 await page.getByLabel('Filter device category').selectOption('Router');
 await page.getByLabel('Filter device site').selectOption('Lab Site');
 const downloaded=page.waitForEvent('download');
 await page.getByRole('button',{name:'Export CSV',exact:true}).click();
 expect((await downloaded).suggestedFilename()).toBe('infrapulse-devices.csv');
});


test('monitoring configuration displays effective settings without write requests',async({page})=>{
 await page.route('**/api/monitoring/config',r=>{
  expect(r.request().method()).toBe('GET');
  return r.fulfill({json:{enabled:false,interval_seconds:90,workers:3,device_failure_threshold:3,service_failure_threshold:3,scheduler_running:false,configuration_source:'environment',network_policy_enabled:true,telegram_enabled:false}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Monitoring',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Monitoring configuration'})).toBeVisible();
 await expect(page.getByText('90 seconds',{exact:true})).toBeVisible();
 await expect(page.getByText('Managed by deployment environment.',{exact:false})).toBeVisible();
});


test('switching device aborts in-flight metadata save and prevents stale UI update',async({page})=>{
 const devices=[
  {id:1,ip_address:'192.0.2.10',hostname:'router-1',vendor:'Lab',status:'online',last_seen:'2026-12-02T10:00:00Z',notes:'first'},
  {id:2,ip_address:'192.0.2.20',hostname:'router-2',vendor:'Lab',status:'online',last_seen:'2026-12-02T10:00:00Z',notes:'second'},
 ];
 let patchAborted=false;
 await page.route('**/api/devices?*',r=>r.fulfill({json:{total:2,devices}}));
 await page.route('**/api/devices/1',async r=>{
  if(r.request().method()==='PATCH'){
   r.request().frame().page().once('requestfailed',req=>{if(req.url().endsWith('/api/devices/1'))patchAborted=true});
   await new Promise(res=>setTimeout(res,400));
   try{await r.fulfill({json:{...devices[0],notes:'updated-1'}})}catch{}
   return;
  }
  return r.fulfill({json:devices[0]});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByText('router-1').click();
 await page.getByRole('button',{name:'Edit metadata'}).click();
 await page.getByLabel('Notes').fill('stale-update');
 await page.getByRole('button',{name:'Save metadata'}).click();
 await page.getByText('router-2').click();
 await expect(page.getByText('second')).toBeVisible();
 await page.waitForTimeout(500);
 await expect(page.getByText('Inventory metadata saved.')).toHaveCount(0);
 await expect(page.getByText('second')).toBeVisible();
 expect(patchAborted).toBeTruthy();
});

test('network events filter and device IP history',async({page})=>{
 const event={id:1,device_id:1,device_uid:'lab-uid',event_type:'IP_CHANGED',source:'discovery',details:{before:'192.0.2.16',after:'192.0.2.17'},created_at:device.last_seen};
 await page.route('**/api/events?*',r=>{
  const filter=new URL(r.request().url()).searchParams.get('event_type');
  return r.fulfill({json:filter==='DEVICE_OFFLINE'?{total:0,events:[]}:{total:1,events:[event]}});
 });
 await page.route('**/api/devices/1/events?*',r=>r.fulfill({json:{total:1,events:[event]}}));
 await page.route('**/api/devices/1/ip-history?*',r=>r.fulfill({json:{total:1,entries:[{id:1,ip_address:device.ip_address,mac_address:null,is_current:true,first_seen:device.last_seen,last_seen:device.last_seen}]}}));
 await page.goto('/');
 const nav=page.getByRole('navigation');
 await nav.getByRole('button',{name:'Events',exact:true}).click();
 await expect(page.getByRole('article').getByText('IP CHANGED',{exact:true})).toBeVisible();
 await page.getByLabel('Filter event type').selectOption('DEVICE_OFFLINE');
 await expect(page.getByText('No events on this page.')).toBeVisible();
 await nav.getByRole('button',{name:'Devices',exact:true}).click();
 await page.getByRole('button',{name:/lab-router/}).click();
 await page.getByRole('tab',{name:'History'}).click();
 await page.getByRole('button',{name:'Show network history'}).click();
 await expect(page.getByText('192.0.2.17 (current)',{exact:true})).toBeVisible();
 await expect(page.getByRole('article').getByText('IP CHANGED',{exact:true})).toBeVisible();
});

test('conflict center filters observed IP conflicts',async({page})=>{
 await page.route('**/api/ip-conflicts?*',r=>{
  const status=new URL(r.request().url()).searchParams.get('status');
  return r.fulfill({json:status==='open'?{total:1,conflicts:[{id:1,ip_address:'192.0.2.40',status:'open',observed_macs:['00:11:22:33:44:55'],device_ids:[1],detected_at:device.last_seen,last_seen_at:device.last_seen}]}:{total:0,conflicts:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Conflicts',exact:true}).click();
 await expect(page.getByText('192.0.2.40 / open')).toBeVisible();
 await page.getByLabel('Filter conflict status').selectOption('resolved');
 await expect(page.getByText('No conflicts on this page.')).toBeVisible();
});

test('asset group creation and bulk changes require explicit confirmation',async({page})=>{
 let groups=[{id:1,name:'Switches',description:null,device_count:0}];
 let writes=0;
 await page.route('**/api/groups',r=>{
  if(r.request().method()==='POST'){
   expect(r.request().postDataJSON()).toEqual({name:'Routers',description:null});
   groups=[...groups,{id:2,name:'Routers',description:null,device_count:0}];
   return r.fulfill({status:201,json:groups[1]});
  }
  return r.fulfill({json:{total:groups.length,groups}});
 });
 await page.route('**/api/inventory/report',r=>r.fulfill({json:{total_devices:1,open_ip_conflicts:0,by_status:{online:1},by_category:[],by_site:[],by_group:[]}}));
 await page.route('**/api/devices/bulk',r=>{
  writes++;
  expect(r.request().postDataJSON()).toEqual({confirm:true,device_ids:[1,2],group_id:2,add_tags:['critical'],site:'HQ'});
  return r.fulfill({json:{updated:2,device_ids:[1,2]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Assets',exact:true}).click();
 await page.getByLabel('Group name').fill('Routers');
 await page.getByRole('button',{name:'Create group'}).click();
 await expect(page.getByText('Group created.')).toBeVisible();
 await page.getByLabel('Device IDs').fill('1, 2, 1');
 await page.getByLabel('Assign group').selectOption('2');
 await page.getByLabel('Add tags').fill('critical');
 await page.getByLabel('Bulk site').fill('HQ');
 const apply=page.getByRole('button',{name:'Apply bulk changes'});
 await expect(apply).toBeDisabled();
 await page.getByRole('checkbox',{name:'Confirm changes to the specified devices'}).check();
 await page.getByLabel('Bulk site').fill('HQ2');
 await expect(apply).toBeDisabled();
 await page.getByLabel('Bulk site').fill('HQ');
 await page.getByRole('checkbox',{name:'Confirm changes to the specified devices'}).check();
 await apply.click();
 await expect(page.getByText('Device changes saved.')).toBeVisible();
 expect(writes).toBe(1);
});
