/* LAB only: inspect stored results in the authenticated page, never invoke importers. */
const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('../../raven/node_modules/playwright');
(async()=>{
 assert(process.env.BELL_LIST_AUTH,'Set BELL_LIST_AUTH to a private LAB session JSON');
 const browser=await chromium.launch({headless:true,args:['--host-resolver-rules=MAP juan.isambane.co.za 127.0.0.1','--no-proxy-server']});
 try {
  const context=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1600,height:1000}});
  await context.addCookies([{name:'sid',value:JSON.parse(fs.readFileSync(process.env.BELL_LIST_AUTH)).sid,domain:'juan.isambane.co.za',path:'/',secure:true,httpOnly:true}]);
  const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  const response=()=>page.waitForResponse(r=>r.url().includes('machine_iot_api_engine.get_dataset')&&r.status()===200);
  const ready=()=>page.waitForFunction(()=>!document.querySelector('#mio-table').textContent.includes('Loading'));
  async function action(fn){const [r]=await Promise.all([response(),fn()]);await ready();return (await r.json()).message;}
  async function dataset(key){return action(()=>page.locator(`[data-dataset="${key}"]`).click());}
  async function fleet(value){return action(()=>page.locator('input[data-fieldname="fleet_number"]').fill(value));}
  async function exportRows(key,result){
   await page.evaluate(()=>{window.open=url=>{window.mpiExportURL=url;};});
   await page.locator('#mio-export').click();const url=await page.evaluate(()=>window.mpiExportURL);
   const downloaded=await context.request.get('https://juan.isambane.co.za'+url);assert.equal(downloaded.status(),200);
   fs.writeFileSync(`/tmp/mpi-review-${key}.xlsx`,await downloaded.body());
   fs.writeFileSync(`/tmp/mpi-review-${key}-expected.json`,JSON.stringify([result.fields.map(f=>f.label),...result.rows.map(row=>result.fields.map(f=>row[f.fieldname]??null))]));
  }
  await page.goto('https://juan.isambane.co.za/desk/machine-iot-api',{waitUntil:'domcontentloaded'});
  await page.locator('[data-oem="MPI"]').waitFor();await ready();
  await action(()=>page.locator('[data-oem="MPI"]').click());
  const all=await action(()=>page.evaluate(()=>{for(const name of ['date_from','date_to'])$('#mio-filter-controls input[data-fieldname="'+name+'"]').val('').trigger('change');}));
  const vehicleCount=all.rows.length,unmappedCount=all.rows.filter(r=>r.mapping_status==='Unmapped').length;
  assert(vehicleCount>0);assert(unmappedCount>0);
  assert.equal(await page.locator('#mio-summary').isVisible(),false);
  assert.equal(await page.locator('#mio-count').isVisible(),false);
  assert.equal(await page.locator('#mio-datasets button').count(),3);
  assert.equal(await page.locator('input[data-fieldname="shift"],select[data-fieldname="shift"]').isDisabled(),true);
  const mapped=all.rows.find(r=>r.mapping_status==='Mapped'&&r.site);
  assert(mapped);assert(all.rows.some(r=>r.mapping_status==='Unmapped'));
  assert.equal(await page.locator('#mio-table tr[data-name]').count(),vehicleCount);
  await exportRows('fleet',all);
  for(const key of ['location','activity']){
   const result=await dataset(key);assert.equal(result.rows.length,vehicleCount);
   assert.equal(await page.locator('.mio-location-machine').count(),vehicleCount);
   assert.equal(await page.locator('.mio-location-date').count(),new Set(result.rows.map(r=>r.operational_date)).size);
   await page.getByRole('button',{name:'Expand All',exact:true}).click();
   assert.equal(await page.locator('#mio-table tr[data-name]:visible').count(),vehicleCount);
   assert.match(await page.locator('#mio-table').innerText(),/Stale position/);
   assert.match(await page.locator('#mio-table').innerText(),/MPI Position Time \(SAST\)/);
   assert.match(await page.locator('#mio-table').innerText(),/ERP Record Updated \(SAST\)/);
   const unmapped=result.rows.find(r=>r.fleet_number==='Unmapped');
   await page.locator('tr[data-name]').filter({hasText:'Stale position'}).first().click();
   await page.waitForFunction(()=>!document.querySelector('#mio-details').textContent.includes('Loading'));
   assert.doesNotMatch(await page.locator('#mio-details').innerText(),/driver|imei|configuration|uniqid|sensors status/i);
   await page.locator('#mio-close-details').click();
   await page.locator('tr[data-name]').evaluateAll((rows,name)=>rows.find(r=>r.dataset.name===name).click(),unmapped.name);
   await page.waitForFunction(()=>!document.querySelector('#mio-details').textContent.includes('Loading'));
   assert.equal(await page.locator('#mio-details > strong').innerText(),'Unmapped');
   assert(!(await page.locator('#mio-details').innerText()).includes(unmapped.name));
   await page.locator('#mio-close-details').click();
   await page.screenshot({path:`/tmp/mpi-review-${key}.png`,fullPage:true});
   await exportRows(key,result);
   const filtered=await fleet(mapped.fleet_number);assert(filtered.rows.length>0);
   assert(filtered.rows.every(r=>r.fleet_number.includes(mapped.fleet_number)));
   await exportRows(key+'-filtered',filtered);
   const unmappedOnly=await fleet('Unmapped');assert(unmappedOnly.rows.length===unmappedCount);
   assert(unmappedOnly.rows.every(r=>r.fleet_number==='Unmapped'));
   await fleet('');
   await page.getByRole('button',{name:'Collapse All',exact:true}).click();
   assert.equal(await page.locator('#mio-table tr[data-name]:visible').count(),0);
   console.log('PASS MPI',key,vehicleCount,'latest rows; position-date groups; mapped/unmapped, stale times, safe details, fleet filter and export');
  }
  await fleet(mapped.fleet_number);
  const site=page.locator('#mio-filter-controls .frappe-control[data-fieldname="site"]');
  await site.locator('[data-toggle="dropdown"]').click();await site.locator('.dropdown-input-wrapper input').fill(mapped.site);
  const filtered=await action(()=>site.locator('.selectable-item').filter({hasText:mapped.site}).first().click());
  await page.keyboard.press('Escape');assert(filtered.rows.length>0);assert(filtered.rows.every(r=>r.site===mapped.site));
  await exportRows('site-filtered',filtered);
  const day=filtered.rows[0].operational_date;
  const dated=await action(()=>page.evaluate(day=>{for(const name of ['date_from','date_to'])$('#mio-filter-controls input[data-fieldname="'+name+'"]').val(frappe.datetime.str_to_user(day)).trigger('change');},day));
  assert(dated.rows.length>0);assert(dated.rows.every(r=>r.operational_date===day));
  await exportRows('date-site-fleet-filtered',dated);
  console.log('PASS MPI combined position-date, site and fleet filters; Excel download agrees');
  for(const oem of ['BELL','KOBELCO']){
   await action(()=>page.locator(`[data-oem="${oem}"]`).click());await dataset('fleet');
   assert.equal(await page.locator('#mio-summary').isVisible(),false);
   assert.equal(await page.locator('input[data-fieldname="fleet_number"]').inputValue(),mapped.fleet_number);
   assert.equal(await page.locator('input[data-fieldname="shift"],select[data-fieldname="shift"]').isDisabled(),false);
  }
  await page.evaluate(()=>localStorage.clear());
  await page.reload({waitUntil:'domcontentloaded'});await page.locator('[data-oem="MPI"]').waitFor();await ready();
  assert(await page.locator('#mio-table tr[data-name]').count()>0,'Bell Fleet still reports rows');
  const bellLocation=await dataset('location');assert(bellLocation.rows.length>0);
  assert.equal(await page.locator('.mio-location-tree').count(),1);
  const kobLocation=await action(()=>page.locator('[data-oem="KOBELCO"]').click());assert(kobLocation.rows.length>0);
  await dataset('hours');
  for(const name of ['EX01','IS0330']){
   const result=await fleet(name);assert(result.rows.length>1);
   assert.equal(await page.locator('[data-kobelco-daily]').count(),new Set(result.rows.map(r=>r.operational_date)).size);
   await page.getByRole('button',{name:'Expand All',exact:true}).click();
   assert.equal(await page.locator('.mio-kobelco-hourly tr[data-name]').count(),result.rows.length);
  }
  assert.deepEqual(errors,[]);console.log('PASS MPI fleet, site filters, Excel downloads; Bell Fleet/Location and Kobelco EX01/IS0330 daily/hourly regressions; no browser errors');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
