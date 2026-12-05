import {test,expect} from '@playwright/test';

test('VLAN intelligence displays bounded evidence and advisory findings',async({page})=>{
 const uid='12345678-1234-4234-8234-123456789abc';
 const observation={device_uid:uid,ip_address:'192.0.2.1',attempt_uid:uid,outcome:'error',error_code:'timeout',attempt_overdue:false,observed_started_at:'2026-12-04T10:00:00Z',observed_finished_at:'2026-12-04T10:00:01Z',freshness:'stale',age_seconds:7200};
 const membership=[{bridge:'bridge-LAN',vlan_id:10,interface:'ether1',bridge_cpu:false,evidence:[{mode:'tagged',dynamic:false,disabled:false}]},{bridge:'bridge-LAN',vlan_id:20,interface:'bridge-LAN',bridge_cpu:true,evidence:[{mode:'current_untagged',dynamic:true,disabled:null}]}];
 let denied=false;
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url());
  if(u.pathname.startsWith('/api/vlan-inventory')){
   if(denied)return r.fulfill({status:403,json:{}});
   if(u.pathname==='/api/vlan-inventory')return r.fulfill({json:{total:1,devices:[observation]}});
   if(u.pathname.endsWith('/summary'))return r.fulfill({json:{observation,counts:{domains:2,memberships:2,findings:1,bridges:1,ports:1,logical_interfaces:0,interfaces:2}}});
   const items=u.pathname.endsWith('/findings')?[{bridge:'bridge-LAN',interface:'ether1',vlan_id:10,code:'pvid_membership_review',severity:'review'}]:membership.filter(m=>(!u.searchParams.get('vlan_id')||String(m.vlan_id)===u.searchParams.get('vlan_id'))&&(!u.searchParams.get('bridge')||m.bridge===u.searchParams.get('bridge')));
   return r.fulfill({json:{observation,total:items.length,items}});
  }
  if(u.pathname==='/api/devices/summary')return r.fulfill({json:{total:0,online:0,offline:0,unknown:0}});
  return r.fulfill({json:{total:0,devices:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'VLAN Intelligence',exact:true}).click();
 await expect(page.getByRole('heading',{name:'VLAN Intelligence',exact:true})).toBeVisible();
 await expect(page.getByText('Observation: stale',{exact:true})).toBeVisible();
 await expect(page.getByText('Last attempt: error · timeout',{exact:true})).toBeVisible();
 const matrix=page.getByRole('table',{name:'VLAN membership bridge-LAN'});
 await expect(matrix.getByRole('rowheader',{name:'bridge-LAN (CPU)'})).toBeVisible();
 await expect(matrix.getByText('dynamic: Yes · disabled: Unknown',{exact:true})).toBeVisible();
 await expect(matrix.getByText('Not on page',{exact:true})).toHaveCount(2);
 await page.getByLabel('VLAN ID filter').fill('4095');
 await expect(page.getByText('Enter a VLAN ID between 1 and 4094.')).toBeVisible();
 await page.getByLabel('VLAN ID filter').fill('10');
 await expect(page.getByText('1 matching records',{exact:true})).toBeVisible();
 await expect(matrix.getByRole('columnheader',{name:'VLAN 20'})).toHaveCount(0);
 await page.getByLabel('VLAN evidence section').selectOption('findings');
 await expect(page.getByText('pvid membership review',{exact:true})).toBeVisible();
 denied=true;
 await page.getByRole('button',{name:'Refresh data',exact:true}).click();
 await expect(page.getByText('VLAN inventory requires API authentication. Check Settings.',{exact:true})).toBeVisible();
 denied=false;
 await page.getByRole('button',{name:'Retry VLAN inventory'}).click();
 await expect(page.getByText('pvid membership review',{exact:true})).toBeVisible();
});
