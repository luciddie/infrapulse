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
