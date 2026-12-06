import {test,expect} from '@playwright/test';

test('storage management presents bounded previews without writes',async({page})=>{
 const requests:string[]=[];
 await page.route('**/ready',r=>r.fulfill({json:{status:'ready'}}));
 await page.route('**/api/**',r=>r.fulfill({json:{devices:[],total:0,online:0,offline:0,unknown:0}}));
 await page.route('**/api/storage/**',async route=>{
  const req=route.request();const path=new URL(req.url()).pathname;requests.push(req.method());
  const dataset={dataset:'health_checks',configured:true,enabled:true,retention_days:30,keep_latest:100,minimum_retention_days:30,minimum_keep_latest:100,apply_supported:false};
  const data=path.endsWith('/policy')?{enabled:true,mode:'dry_run',interval_seconds:3600,batch_size:100,datasets:[dataset],excluded:['inventory'],audit_capacity:100000}:
   path.endsWith('/summary')?{observed_at:'2026-12-05T00:00:00Z',total_bytes:1048576,relations:[{relation:'health_checks',total_bytes:1048576,heap_bytes:524288,index_bytes:524288,estimated_rows:200}],missing_relations:[],audit_count:0,audit_capacity:100000}:
   path.endsWith('/status')?{enabled:true,mode:'dry_run',running:true,leader_last_observed:true,seconds_until_due:60,last_result:null}:
   path.includes('/preview/')?{dataset:'health_checks',mode:'dry_run',outcome:'success',cutoff_at:'2026-11-05T00:00:00Z',candidate_count:100,deleted_count:0,batch_limit_reached:true,batch_size:100,apply_supported:false,advisory_only:true}:{total:0,runs:[]};
  await route.fulfill({json:data});
 });
 await page.goto('/');
 await page.getByRole('navigation').getByRole('button',{name:'Storage Management',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Storage Management',exact:true})).toBeVisible();
 await expect(page.getByRole('table',{name:'Tracked relation sizes'})).toBeVisible();
 await expect(page.getByRole('table',{name:'Retention dataset policies'})).toContainText('Preview only');
 const dataset=page.getByLabel('Preview dataset');
 await expect(dataset).toBeEnabled();
 await dataset.selectOption('health_checks');
 await expect(dataset).toHaveValue('health_checks');
 const preview=page.getByRole('button',{name:'Run dry-run preview'});
 await expect(preview).toBeEnabled();
 await preview.click();
 await expect(page.getByText('health checks · 100+ candidate rows')).toBeVisible();
 await expect(page.getByText('Preview only — apply unavailable. Deleted: 0.')).toBeVisible();
 expect(requests.length).toBeGreaterThanOrEqual(5);
 expect(requests.every(m=>m==='GET')).toBe(true);
});
