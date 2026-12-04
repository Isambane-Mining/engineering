/* LAB-only read-only UI checks. BELL_LIST_AUTH is a private temporary session JSON.
 * Captures comparison screenshots and filtered XLSX downloads under /tmp. */
const fs=require('fs');
const assert=require('node:assert/strict');
const {chromium}=require('../../raven/node_modules/playwright');
const pairs=[['fleet','fleet'],['hours','hours'],['fuel','fuel'],['location','location'],['payload','loads'],['idle','idle'],['levels','levels']];
(async()=>{
 assert(process.env.BELL_LIST_AUTH,'Set BELL_LIST_AUTH to a private authorized LAB session JSON');
 const browser=await chromium.launch({headless:true,args:['--host-resolver-rules=MAP juan.isambane.co.za 127.0.0.1','--no-proxy-server']});
 try {
  const context=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1600,height:1000}});
  await context.addCookies([{name:'sid',value:JSON.parse(fs.readFileSync(process.env.BELL_LIST_AUTH)).sid,domain:'juan.isambane.co.za',path:'/',secure:true,httpOnly:true}]);
  const errors=[];
  const bell=await context.newPage(),kob=await context.newPage();
  for(const page of [bell,kob]){
   page.on('pageerror',e=>errors.push(e.message));
   await page.goto('https://juan.isambane.co.za/desk/machine-iot-api',{waitUntil:'domcontentloaded'});
   await page.locator('[data-oem="KOBELCO"]').waitFor();
  }
  const response=page=>page.waitForResponse(r=>r.url().includes('machine_iot_api_engine.get_dataset')&&r.status()===200);
  const ready=page=>page.waitForFunction(()=>!document.querySelector('#mio-table').textContent.includes('Loading'));
  async function select(page,oem,key){
   if(!(await page.locator(`[data-oem="${oem}"]`).getAttribute('class')).includes('active')){
    await Promise.all([response(page),page.locator(`[data-oem="${oem}"]`).click()]);await ready(page);
   }
   await Promise.all([response(page),page.locator(`[data-dataset="${key}"]`).click()]);await ready(page);
  }
  async function signature(page){return page.evaluate(()=>{
   const table=document.querySelector('#mio-table table');
   const style=el=>el?{bg:getComputedStyle(el).backgroundColor,padding:getComputedStyle(el).padding,font:getComputedStyle(el).fontSize}:null;
   return {headers:table?[...table.querySelector(':scope>thead').querySelectorAll('th')].map(th=>th.textContent.trim()):[],
    header:style(table?.querySelector('th')),band:style(document.querySelector('.mio-date-group td,.mio-location-date>summary'))};
  });}
  for(const [bk,kk]of pairs){
   await select(bell,'BELL',bk);await select(kob,'KOBELCO',kk);
   const b=await signature(bell),k=await signature(kob);
   assert.deepEqual(k.header,b.header,kk+' headers match Bell styling');
   if(kk==='fleet')assert.deepEqual(k.headers,b.headers);
   else assert.deepEqual(k.band,b.band,kk+' date bands match Bell styling');
   assert.equal(await kob.locator('#mio-summary').isVisible(),false);
   assert.equal(await kob.locator('#mio-count').isVisible(),false);
   assert.equal(await kob.locator('[data-dataset="source"]').count(),0);
   await bell.screenshot({path:`/tmp/bell-review-${bk}.png`,fullPage:true});
   await kob.screenshot({path:`/tmp/kobelco-review-${kk}.png`,fullPage:true});
   console.log('PASS Bell/Kobelco side-by-side',bk,'→',kk);
  }
  await select(kob,'KOBELCO','hours');
  for(const fleet of ['EX01','IS0330']){
   await Promise.all([response(kob),kob.locator('input[data-fieldname="fleet_number"]').fill(fleet)]);await ready(kob);
   const daily=kob.locator('[data-kobelco-daily]');assert.equal(await daily.count(),4);
   assert.equal(await kob.locator('.mio-kobelco-hourly:visible').count(),0);
   assert.match(await daily.first().innerText(),new RegExp(fleet==='EX01'?'7909 h':'9382 h'));
   const snapshots=kob.locator('.mio-kobelco-hourly tr[data-name]');assert(await snapshots.count()>24);
   assert((await snapshots.evaluateAll(rows=>rows.map(r=>r.dataset.name))).every(name=>name.includes(fleet)));
   await daily.first().click();assert.equal(await kob.locator('.mio-kobelco-hourly:visible').count(),1);
   await snapshots.first().click();await kob.locator('#mio-details .mio-raw-field').first().waitFor();
   assert.match(await kob.locator('#mio-details').innerText(),/raw_json/);
   assert.match(await kob.locator('#mio-details').innerText(),/fuel tank capacity/);
   await kob.locator('#mio-close-details').click();
   await kob.getByRole('button',{name:'Expand All',exact:true}).click();
   assert.equal(await kob.locator('.mio-kobelco-hourly:visible').count(),4);
   assert.match(await kob.locator('#mio-table').innerText(),/00:00:/);
   await kob.getByRole('button',{name:'Collapse All',exact:true}).click();
   assert.equal(await kob.locator('.mio-kobelco-hourly:visible').count(),0);
   await kob.locator('.mio-date-group').first().click();
   assert.equal(await kob.locator('[data-kobelco-daily]:visible').count(),1);
   assert.equal(await kob.locator('.mio-kobelco-hourly:visible').count(),0,'date expansion preserves closed drill-down');
   console.log('PASS',fleet,await snapshots.count(),'hourly rows; four daily latest rows; details and expansion state');
  }
  const site=kob.locator('#mio-filter-controls .frappe-control[data-fieldname="site"]');
  await site.locator('[data-toggle="dropdown"]').click();
  await site.locator('.dropdown-input-wrapper input').fill('Klipfontein');
  await Promise.all([response(kob),site.locator('.selectable-item').filter({hasText:'Klipfontein'}).first().click()]);
  await ready(kob);await kob.keyboard.press('Escape');
  for(const key of ['fuel','loads','idle','levels','location']){
   await select(kob,'KOBELCO',key);
   assert.equal(await kob.locator('input[data-fieldname="fleet_number"]').inputValue(),'IS0330');
   if(key!=='location')assert.equal(await kob.locator('[data-kobelco-daily]').count(),4);
   else {await kob.getByRole('button',{name:'Expand All',exact:true}).click();assert(await kob.locator('.mio-location-tree tr[data-name]').count()>24);}
  }
  await select(kob,'KOBELCO','fuel');
  await kob.evaluate(()=>{window.open=url=>{window.reviewExportURL=url;};});
  await kob.locator('#mio-export').click();
  const url=await kob.evaluate(()=>window.reviewExportURL);
  const args=new URL('https://juan.isambane.co.za'+url).searchParams;
  const filters=JSON.parse(args.get('filters'));
  assert.equal(filters.fleet_number,'IS0330');assert.deepEqual(filters.site,['Klipfontein']);
  assert.equal(filters.date_from,'2026-12-01');assert.equal(filters.date_to,'2026-12-04');
  const exported=await context.request.get('https://juan.isambane.co.za'+url);
  assert.equal(exported.status(),200);
  const content=await exported.body();assert.equal(content.subarray(0,2).toString(),'PK');
  fs.writeFileSync('/tmp/kobelco-review-filtered.xlsx',content);
  await select(kob,'MPI','fleet');assert.equal(await kob.locator('#mio-summary').isVisible(),true);
  assert.equal(await kob.locator('input[data-fieldname="fleet_number"]').inputValue(),'IS0330');
  assert.deepEqual(errors,[]);
  console.log('PASS site, fleet and MTD filters; live Excel export; MPI navigation; no browser errors');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
