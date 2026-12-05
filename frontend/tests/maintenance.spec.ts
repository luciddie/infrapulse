import {test,expect} from '@playwright/test';

test('maintenance scheduling and cancellation require explicit confirmation',async({page})=>{
 const uid='12345678-1234-4234-8234-123456789abc';
 const windowUid='12345678-1234-4234-8234-123456789def';
 let record:any=null, creates=0,cancels=0,enabled=true;
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url()),method=r.request().method();
  if(u.pathname==='/api/maintenance/summary')return r.fulfill({json:{enabled,server_time:new Date().toISOString(),states:{scheduled:0,active:record?.state==='active'?1:0,ended:0,cancelled:record?.state==='cancelled'?1:0},suppression_count:0,limits:{windows:4096,pending_windows:128,targets_per_window:256,suppressions:100000}}});
  if(u.pathname==='/api/maintenance/windows'){
   if(method==='POST'){
    creates++;const payload=r.request().postDataJSON();expect(payload.device_uid).toBe(uid);expect(payload.starts_at).toBeNull();
    record={window_uid:windowUid,starts_at:new Date().toISOString(),ends_at:payload.ends_at,effective_ends_at:payload.ends_at,cancelled_at:null,reason:payload.reason,target_type:'device',source_group_name:null,state:'active',effective:true,target_count:1,device_uids:[uid]};
    return r.fulfill({status:201,json:record});
   }
   return r.fulfill({json:{total:record?1:0,windows:record?[record]:[]}});
  }
  if(u.pathname.endsWith('/cancel')){cancels++;record={...record,state:'cancelled',effective:false,cancelled_at:new Date().toISOString()};return r.fulfill({json:record})}
  if(u.pathname==='/api/maintenance/suppressions')return r.fulfill({json:{total:0,suppressions:[]}});
  return r.fulfill({json:{total:0,devices:[]}});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Maintenance',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Maintenance Mode',exact:true})).toBeVisible();
 await page.getByLabel('Device UUID',{exact:true}).fill(uid);
 const d=new Date(Date.now()+3600000);d.setMinutes(d.getMinutes()-d.getTimezoneOffset());
 await page.getByLabel('End (local time)',{exact:true}).fill(d.toISOString().slice(0,16));
 await page.getByLabel('Maintenance reason',{exact:true}).fill('Fixture firmware update');
 await page.getByRole('button',{name:'Review maintenance window'}).click();
 await expect(page.getByRole('heading',{name:'Confirm maintenance window'})).toBeVisible();
 expect(creates).toBe(0);
 await page.getByRole('button',{name:'Confirm creation'}).click();
 await expect(page.getByText('Fixture firmware update · active',{exact:true})).toBeVisible();
 expect(creates).toBe(1);
 await page.getByRole('button',{name:'Review cancellation'}).click();
 expect(cancels).toBe(0);
 await page.getByRole('button',{name:'Back without changes'}).click();
 expect(cancels).toBe(0);
 await page.getByRole('button',{name:'Review cancellation'}).click();
 await page.getByRole('button',{name:'Confirm cancellation',exact:true}).click();
 await expect(page.getByText('Fixture firmware update · cancelled',{exact:true})).toBeVisible();
 expect(cancels).toBe(1);
 enabled=false;
 await page.getByRole('button',{name:'Refresh data',exact:true}).click();
 await expect(page.getByText(/disabled — history only/)).toBeVisible();
 await expect(page.getByRole('heading',{name:'Schedule maintenance'})).toHaveCount(0);
});
