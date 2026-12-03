const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
(async()=>{
 const dt='Bell Equipment Fuel Consumption';
 const frappe={listview_settings:{},call:async()=>({message:['active-shift','raw-midnight']})};
 vm.runInNewContext(fs.readFileSync('engineering/engineering/doctype/bell_equipment_fuel_consumption/bell_equipment_fuel_consumption_list.js','utf8'),{frappe,__:x=>x});
 let toggle;
 const list={doctype:dt,start:50,page:{fields_dict:{},add_field(df){toggle={value:0,get_value(){return this.value},change:df.change};return toggle}},refresh(){},get_filters_for_args(){return []}};
 const settings=frappe.listview_settings[dt];settings.onload(list);await list.refresh();
 assert.equal(JSON.stringify(list.get_filters_for_args()),JSON.stringify([[dt,'name','in',['active-shift','raw-midnight']]]));
 assert.equal(settings.get_indicator({import_status:'No Fuel Reading'})[0],'No Fuel Reading');
 toggle.value=1;toggle.change();await list.refresh();assert.equal(list.get_filters_for_args().length,0);assert.equal(list.start,0);
 toggle.value=0;await list.refresh();assert.equal(list.get_filters_for_args().length,1);
 console.log('PASS Fuel default active rows, history toggle, pagination reset and No Fuel Reading indicator');
})().catch(error=>{console.error(error);process.exitCode=1});
