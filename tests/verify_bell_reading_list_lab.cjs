/* Live LAB-only browser audit. BELL_LIST_AUTH points to a private JSON file
 * containing a temporary authorized LAB session sid. Does not edit readings. */
const fs = require('fs');
const assert = require('node:assert/strict');
const { chromium } = require('../../raven/node_modules/playwright');
(async () => {
 assert(process.env.BELL_LIST_AUTH, 'Set BELL_LIST_AUTH to a private temporary LAB session file');
 const browser = await chromium.launch({headless:true,args:['--host-resolver-rules=MAP juan.isambane.co.za 127.0.0.1','--no-proxy-server']});
 try {
  const context = await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1600,height:1000}});
  await context.addCookies([{name:'sid',value:JSON.parse(fs.readFileSync(process.env.BELL_LIST_AUTH)).sid,domain:'juan.isambane.co.za',path:'/',secure:true,httpOnly:true}]);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto('https://juan.isambane.co.za/desk/bell-operating-hours-reading',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>window.cur_list?.doctype==='Bell Operating Hours Reading' && cur_list.data?.length>0,null,{timeout:60000});
  const toggle = page.getByRole('checkbox',{name:'Show Historical Duplicates'});
  await toggle.waitFor({state:'visible',timeout:15000});
  assert.equal(await toggle.isChecked(),false);
  async function queryState() {
   return page.evaluate(async()=>{
    const filters=cur_list.get_filters_for_args();
    const result=await frappe.call({method:'frappe.client.get_list',args:{doctype:cur_list.doctype,fields:['name','duplicate_of'],filters,limit_page_length:1000}});
    return {filters,names:result.message,rendered:cur_list.data.length};
   });
  }
  let state=await queryState();
  assert.equal(state.names.length,66);assert(state.names.every(r=>!r.duplicate_of));
  console.log('PASS live default: 66 canonical records, 52 historical duplicates hidden');
  await Promise.all([page.waitForResponse(r=>r.url().includes("frappe.desk.reportview.get") && r.status()===200),toggle.check()]);
  await page.waitForFunction(()=>cur_list.get_filters_for_args().every(f=>f[1]!=="duplicate_of"),null,{timeout:15000});
  state=await queryState();assert.equal(state.names.length,118);assert.equal(state.names.filter(r=>r.duplicate_of).length,52);
  console.log('PASS live enabled: 118 records available through normal pagination (52 duplicate links intact)');
  const duplicate=state.names.find(r=>r.duplicate_of);
  const doc=await page.evaluate(async name=>(await frappe.call({method:'frappe.client.get',args:{doctype:'Bell Operating Hours Reading',name}})).message,duplicate.name);
  assert.equal(doc.duplicate_of,duplicate.duplicate_of);
  await Promise.all([page.waitForResponse(r=>r.url().includes("frappe.desk.reportview.get") && r.status()===200),toggle.uncheck()]);

  state=await queryState();assert.equal(state.names.length,66);assert(state.names.every(r=>!r.duplicate_of));
  assert.equal(await page.evaluate(()=>cur_list.get_filters_for_args().some(f=>f[1]==='show_historical_duplicates')),false);
  assert.deepEqual(errors, [], 'no browser errors');
  console.log('PASS live disabled: 66 canonical records; direct duplicate document access preserved');
 } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1});
