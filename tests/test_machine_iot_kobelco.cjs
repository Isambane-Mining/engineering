/* Browser-only Kobelco layout contracts, no login or writes. */
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('../../raven/node_modules/playwright');
const root = path.resolve(__dirname, '..');
(async () => {
 const browser = await chromium.launch({headless:true});
 try {
  const page = await browser.newPage({viewport:{width:1500,height:1000}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.setContent('<main id="wrapper"></main>');
  await page.addScriptTag({path:path.resolve(root,'../frappe/node_modules/jquery/dist/jquery.js')});
  await page.addStyleTag({path:path.join(root,'engineering/public/css/engineering.css')});
  await page.evaluate(()=>{
   window.calls=[];
   const keys=['fleet','hours','location','loads','idle','levels','fuel','source'];
   window.frappe={pages:{'machine-iot-api':{}},datetime:{get_today:()=> '2026-12-04'},session:{user:'test'},
    model:{with_doctype:(_dt,cb)=>cb()},ui:{make_app_page:({parent})=>({body:parent}),form:{make_control:({parent,df})=>{
     const input=$('<input>').attr('data-fieldname',df.fieldname).appendTo(parent);
     input.on('input change',()=>df.onchange());
     return {$input:input,refresh(){},get_value:()=>df.fieldname==='site'?[]:input.val(),set_value(value){input.val(value);}};
    }}},call(opts){
     calls.push(opts);
     if(opts.method.endsWith('get_catalogue')) return opts.callback({message:{BELL:[{key:'fleet',label:'Fleet'}],KOBELCO:keys.map(key=>({key,label:{fleet:'Fleet',hours:'Operating Hours',location:'Location & Movement',loads:'Loads',idle:'Idling Time',levels:'Fuel & DEF Levels',fuel:'Fuel Usage'}[key]})),MPI:[{key:'fleet',label:'Fleet'}]}});
     if(opts.method.endsWith('get_record'))return opts.callback({message:{doctype:'Kobelco Results',record:{fleet_number:'EX01',fuel_tank_capacity:300},raw:{raw_json:'{"zero":0}'}}});
     const rows=[{name:'old',fleet_number:'EX01',snapshot_timestamp:'2026-12-03 23:00:00 SAST',operational_date:'2026-12-03'},
      {name:'new',fleet_number:'EX01',snapshot_timestamp:'2026-12-04 01:00:00 SAST',operational_date:'2026-12-04'},
      {name:'midnight',fleet_number:'EX01',snapshot_timestamp:'2026-12-04 00:00:00 SAST',operational_date:'2026-12-04'}]
      .map(r=>({...r,model:'SK850',mapping_status:'Mapped',site:'Mine',fetched_at:'2026-12-04 01:05:00 SAST',operating_hours:0,pto_hours:r.name==='midnight'?100:null,operating_hours_timestamp:'2026-12-03 22:00:00 SAST',engine_status:'Stopped',engine_status_timestamp:'2026-12-03 22:00:00 SAST',data_quality:window.omitWarnings?'OK':'Invalid OEM timestamp <warning>',source_time_warning:window.omitWarnings?'':'Invalid OEM timestamp <warning>'}));
     opts.callback({message:{label:opts.args.dataset,doctype:'Kobelco Results',fields:[{fieldname:'fleet_number',label:'Fleet Number'},{fieldname:'mapping_status',label:'Mapping Status'}],rows:opts.args.dataset==='fleet'?[rows[0]]:rows,summary:{},comparison:[],has_more:false}});
    }};
  });
  await page.addScriptTag({path:path.join(root,'engineering/engineering/page/machine_iot_api/machine_iot_api.js')});
  await page.evaluate(()=>frappe.pages['machine-iot-api'].on_page_load(document.querySelector('#wrapper')));
  await page.locator('[data-oem="KOBELCO"]').click();
  assert.equal(await page.locator('#mio-fleet-totals .indicator-pill').count(),2);
  assert.equal(await page.locator('#mio-summary').isVisible(),false);
  assert.equal(await page.locator('#mio-count').isVisible(),false);
  assert.equal(await page.locator('[data-dataset="source"]').count(),0);
  await page.locator('[data-dataset="hours"]').click();
  assert.equal(await page.locator('.mio-kobelco-daily > tbody > .mio-date-group').count(),2);
  assert.equal(await page.locator('tr[data-kobelco-daily]').count(),2);
  assert.equal(await page.locator('.mio-kobelco-hourly:visible').count(),0);
  const daily=page.locator('tr[data-kobelco-daily]').first();
  assert.match(await daily.innerText(),/0 h/);
  assert.match(await daily.innerText(),/—/);
  assert.doesNotMatch(await daily.innerText(),/100 h/);
  await daily.click();
  assert.equal(await page.locator('.mio-kobelco-hourly:visible').count(),1);
  assert.equal(await page.locator('#mio-details-panel').isVisible(),false);
  await daily.press('Enter');
  assert.equal(await page.locator('.mio-kobelco-hourly:visible').count(),0);
  await page.getByRole('button',{name:'Expand All',exact:true}).click();
  assert.deepEqual(await page.locator('.mio-kobelco-hourly tr[data-name]').evaluateAll(rows=>rows.map(r=>r.dataset.name)),['new','midnight','old']);
  await page.locator('.mio-date-group').first().click();
  assert.equal(await page.locator('.mio-kobelco-hourly:visible').count(),1);
  await page.locator('.mio-date-group').first().click();
  assert.equal(await page.locator('.mio-kobelco-hourly:visible').count(),2);
  const row=page.locator('.mio-kobelco-hourly tr[data-name="new"]');
  assert.match(await row.innerText(),/01:00:00/);
  assert.match(await row.innerText(),/0 h/);
  assert.match(await row.innerText(),/—/);
  assert.match(await page.locator('#mio-table').innerText(),/Timestamp warning/);
  assert.match(await row.locator('.indicator-pill').getAttribute('title'),/Invalid OEM timestamp <warning>/);
  await row.click();
  assert.match(await page.locator('#mio-details').innerText(),/300/);
  assert.match(await page.locator('#mio-details').innerText(),/"zero":0/);
  await page.evaluate(()=>{window.omitWarnings=true;});
  for(const key of ['location','loads','idle','levels','fuel']) {
   await page.locator(`[data-dataset="${key}"]`).click();
   assert.equal(await page.locator(key==='location'?'.mio-location-tree':'.mio-kobelco-daily').count(),1);
   if(key!=='location')assert.equal(await page.locator('tr[data-kobelco-daily]').count(),2);
   if(key==='loads') {
    await page.getByRole('button',{name:'Expand All',exact:true}).click();
    assert.match(await page.locator('#mio-table').innerText(),/No reading/);
   }
  }
  await page.getByRole('button',{name:'Expand All',exact:true}).click();
  assert.match(await page.locator('#mio-table').innerText(),/Cumulative Fuel Consumption/);
  assert.match(await page.locator('#mio-table').innerText(),/Last 24 Hours/);
  assert.doesNotMatch(await page.locator('#mio-table').innerText(),/Tank Capacity/);
  assert.deepEqual(await page.evaluate(()=>calls.filter(c=>c.method.endsWith('get_dataset')).at(-1).args.filters.date_from),'2026-12-01');
  assert.deepEqual(errors,[]);
  console.log('PASS Kobelco sections, Bell-style daily rows, hourly drill-down, SAST midnight, newest-first snapshots, zeros/missing, warnings, details, separate fuel measures and MTD filters.');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
