import {test,expect} from '@playwright/test';

test('configuration backup metadata and filters',async({page})=>{
 const uid='12345678-1234-4234-8234-123456789abc';
 const stamp='2026-12-04T10:00:00Z';
 const archive={archive_uid:'12345678-1234-4234-8234-123456789abd',attempt_id:'12345678-1234-4234-8234-123456789abe',device_uid:uid,expected_ip:'192.0.2.10',schema_version:1,started_at:stamp,finished_at:stamp,payload_size:1024};
 const attempt={attempt_id:archive.attempt_id,device_uid:uid,expected_ip:archive.expected_ip,started_at:stamp,finished_at:stamp,outcome:'success',error_code:null};
 let denied=false;
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url());
  if(u.pathname.startsWith('/api/configuration-backups/')){
   if(denied)return r.fulfill({status:403,json:{}});
   const match=!u.searchParams.get('device_uid')||u.searchParams.get('device_uid')===uid;
   if(u.pathname.endsWith('/summary'))return r.fulfill({json:{total_archives:match?1:0,payload_bytes:match?1024:0,last_archive_at:match?stamp:null,archived_devices:match?1:0,successful_attempts:match?1:0,failed_attempts:0,running_attempts:0}});
   if(u.pathname.endsWith('/archives'))return r.fulfill({json:{total:match?1:0,archives:match?[archive]:[]}});
   const show=match&&u.searchParams.get('outcome')!=='error';
   return r.fulfill({json:{total:show?1:0,attempts:show?[attempt]:[]}});
  }
  if(u.pathname==='/api/devices/summary')return r.fulfill({json:{total:0,online:0,offline:0,unknown:0}});
  return r.fulfill({json:{total:0,devices:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Configuration Backups',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Configuration Backups',exact:true})).toBeVisible();
 await expect(page.getByText('192.0.2.10 · Schema 1')).toBeVisible();
 await expect(page.getByText('1 matching archives')).toBeVisible();
 await page.getByLabel('Filter backup outcome').selectOption('error');
 await expect(page.getByText('No backup attempts on this page.')).toBeVisible();
 await page.getByLabel('Filter backup device UUID').fill('bad');
 await page.getByRole('button',{name:'Apply device filter'}).click();
 await expect(page.getByText('Enter a valid device UUID.')).toBeVisible();
 await page.getByLabel('Filter backup device UUID').fill('12345678-1234-4234-8234-123456789fff');
 await page.getByRole('button',{name:'Apply device filter'}).click();
 await expect(page.getByText('No configuration archives on this page.')).toBeVisible();
 denied=true;
 await page.getByRole('button',{name:'Clear device filter'}).click();
 await expect(page.getByText('Configuration backups require API authentication. Check Settings.')).toBeVisible();
 denied=false;
 await page.getByRole('button',{name:'Retry backups'}).click();
 await expect(page.getByText('1 matching archives')).toBeVisible();
});
