import {test,expect} from '@playwright/test';
const device={id:1,ip_address:'192.0.2.17',hostname:'lab-router',vendor:'LabTest',mac_address:null,status:'online',last_seen:'2026-12-01T10:00:00Z'};
test.beforeEach(async({page})=>{
 await page.route('**/api/**',async route=>{
 const path=new URL(route.request().url()).pathname;
 const data:Record<string,unknown>={'/api/devices':{total:1,devices:[device]},'/api/interfaces':[{name:'lo',ip:'127.0.0.1',network:'127.0.0.0/8',description:'Loopback'}],'/api/services':{services:[]},'/api/incidents':{incidents:[]},'/api/service-incidents':{incidents:[]},'/api/scans':{scans:[]},'/api/devices/1/health':{checks:[]},'/api/scan':{scan_id:'test-scan'},'/api/scans/test-scan':{status:'completed',scanned_hosts:1}};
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
 await page.getByRole('textbox',{name:'Search loaded devices'}).fill('nonexistent');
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
 await page.getByRole('checkbox').check();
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
 await page.getByRole('checkbox').check();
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
 await page.getByRole('checkbox').check();
 await page.getByRole('button',{name:'Start scan'}).click();
 await expect(page.getByRole('alert')).toContainText('Scan outcome unknown');
 await nav.getByRole('button',{name:'History',exact:true}).click();
 await nav.getByRole('button',{name:'Discovery',exact:true}).click();
 await page.getByRole('checkbox').check();
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
 await page.getByRole('button',{name:'I checked History; allow another request'}).click();
 await expect(page.getByRole('checkbox')).not.toBeChecked();
 await expect(page.getByRole('button',{name:'Start scan'})).toBeDisabled();
});


test('large loaded inventory filters, sorts and paginates without overflow',async({page})=>{
 const many=Array.from({length:32},(_,i)=>({...device,id:i+1,ip_address:'192.0.2.'+(32-i),hostname:'lab-device-'+String(32-i).padStart(2,'0')+'-long-hostname-example',status:i%2?'offline':'online'}));
 await page.route('**/api/devices?*',r=>r.fulfill({json:{total:600,devices:many}}));
 await page.goto('/');
 await expect(page.getByText('API connected')).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Devices',exact:true}).click();
 await expect(page.getByText('Only the first 32 devices are loaded.',{exact:false})).toBeVisible();
 await page.getByLabel('Devices per page').selectOption('12');
 await expect(page.locator('.device-grid .device')).toHaveCount(12);
 await expect(page.locator('.device-grid .device').first()).toContainText('192.0.2.1');
 await page.getByRole('button',{name:'Next',exact:true}).click();
 await expect(page.getByText('Page 2 of 3')).toBeVisible();
 await page.getByLabel('Filter device status').selectOption('offline');
 await expect(page.getByText('Page 1 of 2')).toBeVisible();
 await expect(page.locator('.device-grid .device').first()).toContainText('offline');
 await page.getByLabel('Sort devices').selectOption('hostname');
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
 await page.getByRole('checkbox').check();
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
 await expect(page.locator('select')).toHaveValue('1');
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
});
