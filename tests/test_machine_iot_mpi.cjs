/* Browser-only MPI presentation contracts, no login or writes. */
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
   window.frappe={pages:{'machine-iot-api':{}},datetime:{get_today:()=> '2026-12-04'},session:{user:'test'},
    model:{with_doctype:(_dt,cb)=>cb()},ui:{make_app_page:({parent})=>({body:parent}),form:{make_control:({parent,df})=>{
     const input=$('<input>').attr('data-fieldname',df.fieldname).appendTo(parent);
     input.on('input change',()=>df.onchange());
     return {$input:input,refresh(){},get_value:()=>df.fieldname==='site'?[]:input.val(),set_value(value){input.val(value);}};
    }}},call(opts){
     calls.push(opts);
     if(opts.method.endsWith('get_catalogue'))return opts.callback({message:Object.fromEntries(['BELL','KOBELCO','MPI'].map(o=>[o,['fleet','location','activity'].map(key=>({key,label:key}))]))});
     if(opts.method.endsWith('get_record'))return opts.callback({message:{doctype:'MPI Results',record:{fleet_number:'IS1',position_timestamp:'2026-12-03 23:59:00 SAST',modified:'2026-12-04 10:00:00 SAST',movement_duration:'00:00:00'},raw:{}}});
     const rows=[{name:'device-internal-1',fleet_number:'IS1',model:'Truck',mapping_status:'Mapped',site:'Mine',operational_date:'2026-12-03',position_timestamp:'2026-12-03 23:59:00 SAST',position_status:'Stale position',data_quality:'Stale measurement (>24 hours)'},
      {name:'device-internal-2',fleet_number:'Unmapped',mapping_status:'Unmapped',operational_date:'2026-12-04',position_timestamp:'2026-12-04 00:00:00 SAST',position_status:'Current position',data_quality:'Unknown site'}]
      .map(r=>({...r,modified:'2026-12-04 10:00:00 SAST',latitude:0,longitude:0,speed:0,current_mileage:0,initial_mileage:null,movement_duration:'00:00:00',parking_time:'1d 01:01:01'}));
     const fields=opts.args.dataset==='fleet'?['fleet_number','model','mapping_status','site']:['position_timestamp','speed','current_mileage','initial_mileage','movement_duration','parking_time','modified','position_status'];
     opts.callback({message:{label:opts.args.dataset,doctype:'MPI Results',fields:fields.map(f=>({fieldname:f,label:f})),rows,summary:{},comparison:[],has_more:false}});
    }};
  });
  await page.addScriptTag({path:path.join(root,'engineering/engineering/page/machine_iot_api/machine_iot_api.js')});
  await page.evaluate(()=>frappe.pages['machine-iot-api'].on_page_load(document.querySelector('#wrapper')));
  await page.locator('[data-oem="MPI"]').click();
  assert.equal(await page.locator('#mio-summary').isVisible(),false);
  assert.equal(await page.locator('#mio-fleet-totals .indicator-pill').count(),2);
  assert(await page.locator('.mio-mpi-fleet th,.mio-mpi-fleet td').evaluateAll(cells=>cells.every(cell=>getComputedStyle(cell).textAlign==='center')));

  assert.equal(await page.locator('input[data-fieldname="shift"]').isDisabled(),true);
  assert.equal(await page.locator('input[data-fieldname="import_status"]').isDisabled(),true);
  for(const key of ['location','activity']) {
   await page.locator(`[data-dataset="${key}"]`).click();
   assert.equal(await page.locator('.mio-location-date').count(),2);
   assert.equal(await page.locator('.mio-location-machine').count(),2);
   await page.getByRole('button',{name:'Expand All',exact:true}).click();
   assert.equal(await page.locator('#mio-table tr[data-name]:visible').count(),2);
   const format=await page.locator('.mio-mpi-telemetry').first().evaluate(table=>({
    centred:[...table.querySelectorAll('th,td')].every(cell=>getComputedStyle(cell).textAlign==='center'),
    statusHeader:table.querySelector('thead th:last-child').classList.contains('mio-mpi-status'),
    statusWidth:getComputedStyle(table.querySelector('tbody td:last-child')).minWidth,
    divider:getComputedStyle(table.querySelector('tbody td:nth-child(2)')).borderLeftWidth,
    statusVisible:table.querySelector('tbody td:last-child').getBoundingClientRect().right<=table.parentElement.getBoundingClientRect().right+1
   }));
   assert.equal(format.centred,true);assert.equal(format.statusHeader,true);
   assert.equal(format.statusWidth,'190px');assert.equal(format.divider,'1px');assert.equal(format.statusVisible,true);

   const text=await page.locator('#mio-table').innerText();
   assert.doesNotMatch(text,/device-internal|hourly|Snapshot/);
   assert.match(text,/23:59:00/);assert.match(text,/00:00:00/);assert.match(text,/Stale position/);assert.match(text,/—/);
   await page.locator('tr[data-name="device-internal-1"]').click();
   assert.match(await page.locator('#mio-details').innerText(),/00:00:00/);
   await page.getByRole('button',{name:'Collapse All',exact:true}).click();
   assert.equal(await page.locator('#mio-table tr[data-name]:visible').count(),0);
  }
  await page.locator('[data-oem="KOBELCO"]').click();
  assert.equal(await page.locator('input[data-fieldname="shift"]').isDisabled(),false);
  assert.deepEqual(errors,[]);
  console.log('PASS MPI compact fleet, date/fleet groups, latest rows, zeros/missing, durations, stale timestamps, details, scoped filters and OEM switching.');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
