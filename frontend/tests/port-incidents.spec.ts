import {test,expect} from '@playwright/test';

test('port incidents show delivery status and server-side filters',async({page})=>{
 const stamp='2026-12-04T10:00:00Z';
 const uid='12345678-1234-4234-8234-123456789abc';
 const incident={id:'1',device_uid:uid,collector:'snmp',interface_name:'ether1',kind:'link_down',rule_enabled:true,status:'open',reason:'observed_link_down',started_at:stamp,resolved_at:null,opened_value:null,resolved_value:null,recovery_reason:null,notifications:{open:{status:'sent',attempts:1,sent_at:stamp}}};
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>{
  const url=new URL(r.request().url());
  if(url.pathname==='/api/port-incidents/summary')return r.fulfill({json:{total_incidents:1,open_incidents:1,resolved_incidents:0}});
  if(url.pathname==='/api/port-incidents'){
   const matches=url.searchParams.get('status')!=='resolved'&&(!url.searchParams.get('kind')||url.searchParams.get('kind')==='link_down');
   return r.fulfill({json:{total:matches?1:0,incidents:matches?[incident]:[]}});
  }
  if(url.pathname==='/api/port-alert-rules')return r.fulfill({json:{total:1,rules:[{id:'1',device_uid:uid,collector:'snmp',expected_name:'ether1',kind:'link_down',enabled:true,last_outcome:'observed_link_down',cursor_at:stamp}]}});
  if(url.pathname==='/api/devices/summary')return r.fulfill({json:{total:0,online:0,offline:0,unknown:0}});
  return r.fulfill({json:{total:0,devices:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Port Incidents',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Port Incidents',exact:true})).toBeVisible();
 await expect(page.getByText('Port down / open',{exact:true})).toBeVisible();
 await expect(page.getByText(/Telegram open: sent/)).toBeVisible();
 await expect(page.getByText('1 configured rules')).toBeVisible();
 await page.getByLabel('Filter port incident status').selectOption('resolved');
 await expect(page.getByText('No port incidents on this page.')).toBeVisible();
 await page.getByLabel('Filter port incident status').selectOption('open');
 await page.getByLabel('Filter port incident type').selectOption('flapping');
 await expect(page.getByText('No port incidents on this page.')).toBeVisible();
});
