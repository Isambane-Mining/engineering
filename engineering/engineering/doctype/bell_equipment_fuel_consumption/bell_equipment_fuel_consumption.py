import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime

from engineering.controllers.bell_fuel_history import HISTORY_FIELDS, litres
from engineering.controllers.bell_import_history import IMPORT_HISTORY_WRITE
from engineering.controllers.bell_measurement_identity import measurement_identity


def on_doctype_update():
    from frappe.database.schema import get_definition
    column=frappe.db.sql("SHOW COLUMNS FROM `tabBell Equipment Fuel Consumption` LIKE 'fuel_consumed'",as_dict=True)[0]
    if column.Null=='NO' or column.Default is not None:
        field=frappe.get_meta('Bell Equipment Fuel Consumption').get_field('fuel_consumed')
        definition=get_definition(field.fieldtype,precision=field.precision,length=field.length)
        frappe.db.sql_ddl(f'ALTER TABLE `tabBell Equipment Fuel Consumption` MODIFY COLUMN `fuel_consumed` {definition} NULL DEFAULT NULL')


class BellEquipmentFuelConsumption(Document):
    def validate(self):
        if self.get('expected_identity'):
            if measurement_identity(self.site,self.asset,self.shift_end)!=self.expected_identity:
                frappe.throw('Fuel expected identity does not match the machine, site and shift end.')
            if self.import_status=='Success':
                try:litres(self.fuel_consumed,self.fuel_units)
                except ValueError:frappe.throw('Successful fuel records require finite nonnegative litres, including zero.')
                if not self.measurement_timestamp or get_datetime(self.measurement_timestamp)!=get_datetime(self.shift_end):
                    frappe.throw('Accepted fuel measurement must match the expected shift end.')
            elif self.fuel_consumed not in (None,'') or self.measurement_timestamp:
                frappe.throw('Unsuccessful scheduled fuel records must have blank accepted measurements.')
        if self.flags.get('bell_import_history_write') is not IMPORT_HISTORY_WRITE:
            previous=self.get_doc_before_save()
            def values(rows):
                return [[get_datetime(r.get(f)).isoformat() if r.get(f) and f in ('pulled_at','returned_timestamp')
                         else str(r.get(f) or '') for f in HISTORY_FIELDS] for r in rows]
            if values(previous.get('import_history',[]) if previous else [])!=values(self.get('import_history',[])):
                frappe.throw('Bell Fuel Import History is read-only and managed by the importer.')

    def get_valid_dict(self,*args,**kwargs):
        values=super().get_valid_dict(*args,**kwargs)
        if self.fuel_consumed in (None,''):values['fuel_consumed']=None
        return values
