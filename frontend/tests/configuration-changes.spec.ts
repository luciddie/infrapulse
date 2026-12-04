import {test,expect} from '@playwright/test';

test('configuration changes expose counts and distinguish baseline from unchanged',async({page})=>{
 const uid='12345678-1234-4234-8234-123456789abc';
 const before='12345678-1234-4234-8234-123456789abd';
 const after='12345678-1234-4234-8234-123456789abe';
 const stamp='2026-12-04T10:00:00Z';
 const counts=Object.fromEntries(['config_interfaces','config_bridges','config_bridge_ports','config_bridge_vlans','config_vlans','config_ipv4'].map(resource=>[resource,{added:0,removed:0,modified:resource==='config_bridge_ports'?1:0}]));
 const records=[
  {current_archive_uid:after,previous_archive_uid:before,device_uid:uid,evaluated_at:stamp,status:'changed',error_code:null,counts,totals:{added:0,removed:0,modified:1}},
  {current_archive_uid:before,previous_archive_uid:null,device_uid:uid,evaluated_at:stamp,status:'baseline',error_code:null,counts:null,totals:null}
 ];
 let denied=false;
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url());
  if(u.pathname.startsWith('/api/configuration-diffs')){
   if(denied)return r.fulfill({status:403,json:{}});
   const match=!u.searchParams.get('device_uid')||u.searchParams.get('device_uid')===uid;
   if(u.pathname.endsWith('/summary'))return r.fulfill({json:{total:match?2:0,statuses:{baseline:match?1:0,changed:match?1:0,unchanged:0,incompatible:0,error:0},evaluation_enabled:true}});
   const status=u.searchParams.get('status');
   const comparisons=match?records.filter(x=>!status||x.status===status):[];
   return r.fulfill({json:{total:comparisons.length,comparisons}});
  }
  if(u.pathname==='/api/devices/summary')return r.fulfill({json:{total:0,online:0,offline:0,unknown:0}});
  return r.fulfill({json:{total:0,devices:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Configuration Changes',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Configuration Changes',exact:true})).toBeVisible();
 await expect(page.getByText('2 matching comparisons')).toBeVisible();
 await expect(page.getByText('No comparable change counts.')).toBeVisible();
 await page.getByRole('button',{name:'Show resource counts'}).click();
 await expect(page.getByText('Bridge Ports',{exact:true})).toBeVisible();
 await expect(page.locator('.audit-entry').filter({has:page.getByText('Bridge Ports',{exact:true})}).filter({hasNot:page.getByRole('button',{name:'Hide resource counts'})}).getByText('+0 added · −0 removed · 1 modified',{exact:true})).toBeVisible();
 await page.getByLabel('Filter comparison status').selectOption('baseline');
 await expect(page.getByText('1 matching comparisons')).toBeVisible();
 await expect(page.getByRole('button',{name:'Show resource counts'})).toHaveCount(0);
 await page.getByLabel('Filter change device UUID').fill('bad');
 await page.getByRole('button',{name:'Apply device filter'}).click();
 await expect(page.getByText('Enter a valid device UUID.')).toBeVisible();
 await page.getByLabel('Filter change device UUID').fill('12345678-1234-4234-8234-123456789fff');
 await page.getByRole('button',{name:'Apply device filter'}).click();
 await expect(page.getByText('No configuration comparisons on this page.')).toBeVisible();
 denied=true;
 await page.getByRole('button',{name:'Clear device filter'}).click();
 await expect(page.getByText('Configuration changes require API authentication. Check Settings.')).toBeVisible();
 denied=false;
 await page.getByRole('button',{name:'Retry changes'}).click();
 await expect(page.getByText('1 matching comparisons')).toBeVisible();
});
