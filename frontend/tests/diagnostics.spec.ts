import {test,expect,type Page} from '@playwright/test';
const uid='12345678-1234-4234-8234-123456789012';
const run='98765432-1234-4234-8234-123456789012';
const stamp='2026-12-05T00:00:00Z';
const base='/api/diagnostics/devices/'+uid;
const evidence={source:'health_checks',observation_id:1,observed_at:stamp,freshness:'fresh',state:'success',latency_ms:2,latency_upper_bound_ms:null,identity_verified:false};
const passive={device_uid:uid,current_ip:'192.0.2.17',observed_at:stamp,freshness_seconds:300,mode:'passive',network_io:false,health:evidence,services:[{service_id:7,protocol:'tcp',enabled:true,observation:evidence},{service_id:8,protocol:'http',enabled:true,observation:evidence}],services_truncated:false,incidents:{device:[],services:[],ports:[],device_truncated:false,services_truncated:false,ports_truncated:false},topology:{interfaces:[],neighbors:[],collections:[],interfaces_truncated:false,neighbors_truncated:false,forwarding_verified:false}};
const correlation={device_uid:uid,observed_at:stamp,hypotheses:[],missing_evidence:['fresh_interface_observation'],truncated:false,network_io:false};
const probe={device_uid:uid,ip_address:'192.0.2.17',service_id:7,protocol:'tcp',status:'open',latency_ms:2,status_code:null,observed_at:stamp};
const entry={run_uid:run,device_uid:uid,kind:'passive',created_at:stamp,observed_at:stamp,schema_version:1,result:passive};
async function setup(page:Page){
 const writes:{path:string;body:unknown}[]=[];
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',async r=>{
  const req=r.request(),url=new URL(req.url()),path=url.pathname;
  if(path==='/api/devices')return r.fulfill({json:{total:1,devices:[{id:1,device_uid:uid,ip_address:'192.0.2.17',hostname:'lab-router',status:'online'}]}});
  if(!path.startsWith(base))return r.fulfill({status:404,json:{}});
  expect(req.headers()['x-api-key']).toBe('test-key');
  if(req.method()==='POST'){
   writes.push({path,body:req.postDataJSON()});
   return r.fulfill({json:path.endsWith('/probes')?probe:entry});
  }
  return r.fulfill({json:path===base?passive:path.endsWith('/correlation')?correlation:path.endsWith('/history')?{entries:[entry],has_more:false}:entry});
 });
 await page.goto('/');
 return writes;
}
async function open(page:Page){
 await page.getByRole('navigation').getByRole('button',{name:'Settings',exact:true}).click();
 await page.getByLabel('API key',{exact:true}).fill('test-key');
 await page.getByRole('button',{name:'Apply key'}).click();
 await page.getByRole('navigation').getByRole('button',{name:'Diagnostics',exact:true}).click();
 await page.getByLabel('Diagnostic device').selectOption(uid);
 await expect(page.getByRole('region',{name:'Passive evidence'})).toBeVisible();
}
test('diagnostics requires key and explicit inventory selection',async({page})=>{
 const writes=await setup(page);
 await page.getByRole('navigation').getByRole('button',{name:'Diagnostics',exact:true}).click();
 await expect(page.getByText('Enter an API key in Settings to use diagnostics.')).toBeVisible();
 await open(page);
 await expect(page.getByText('Not verified',{exact:true}).first()).toBeVisible();
 await expect(page.getByText('No supported hypotheses in this snapshot.',{exact:false})).toBeVisible();
 expect(writes).toEqual([]);
});
test('active probe requires confirmation, excludes HTTP and sends only selected service',async({page})=>{
 const writes=await setup(page);await open(page);
 const button=page.getByRole('button',{name:'Run active probe'});
 await expect(button).toBeDisabled();
 await expect(page.getByLabel('Probe target').locator('option')).toHaveCount(2);
 await page.getByLabel('Probe target').selectOption('7');
 await page.getByLabel('I authorize this single active network probe').check();
 await button.click();
 await expect(page.getByRole('heading',{name:'Probe result'})).toBeVisible();
 await expect(button).toBeDisabled();
 expect(writes).toEqual([{path:base+'/probes',body:{confirm:true,service_id:7}}]);
});
test('history read and explicit passive save',async({page})=>{
 const writes=await setup(page);await open(page);
 await page.getByRole('button',{name:'passive / '+stamp}).click();
 await expect(page.getByRole('region',{name:'Snapshot details'})).toContainText(run);
 expect(writes).toEqual([]);
 await page.getByRole('button',{name:'Save passive snapshot'}).click();
 await expect(page.getByText('Snapshot saved: '+run)).toBeVisible();
 expect(writes).toEqual([{path:base+'/history',body:{kind:'passive'}}]);
});
