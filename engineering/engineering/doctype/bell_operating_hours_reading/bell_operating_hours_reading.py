from frappe.model.document import Document
import frappe

from engineering.controllers.bell_measurement_identity import measurement_identity, measurement_title, meter_value
from engineering.controllers.machine_iot_bell import local_datetime


def on_doctype_update():
    # Frappe creates all Float columns NOT NULL, even for optional fields.
    # Keep this override on schema sync so failed attempts can retain SQL NULL.
    from frappe.database.schema import get_definition

    column = frappe.db.sql(
        "SHOW COLUMNS FROM `tabBell Operating Hours Reading` LIKE 'operating_hours'",
        as_dict=True,
    )[0]
    if column.Null == 'NO' or column.Default is not None:
        field = frappe.get_meta('Bell Operating Hours Reading').get_field('operating_hours')
        definition = get_definition(field.fieldtype, precision=field.precision, length=field.length)
        frappe.db.sql_ddl(
            f'ALTER TABLE `tabBell Operating Hours Reading` '
            f'MODIFY COLUMN `operating_hours` {definition} NULL DEFAULT NULL'
        )


class BellOperatingHoursReading(Document):
    def validate(self):
        if self.get('expected_identity'):
            from frappe.utils import get_datetime
            if measurement_identity(self.site,self.asset,self.shift_end)!=self.expected_identity:
                frappe.throw('Bell expected shift identity does not match the record.')
            if self.import_status=='Success' and get_datetime(self.source_measurement_timestamp)!=get_datetime(self.shift_end):
                frappe.throw('Accepted Bell measurement must match the expected shift end.')
            if self.import_status=='No Hours' and (self.operating_hours not in (None,'') or self.source_measurement_timestamp):
                frappe.throw('No Hours records must have blank accepted meter fields.')
        from engineering.controllers.bell_import_history import IMPORT_HISTORY_WRITE
        if self.flags.get('bell_import_history_write') is not IMPORT_HISTORY_WRITE:
            previous=self.get_doc_before_save()
            old=previous.get('import_history',[]) if previous else []
            fields=('attempt_identity','pulled_at','attempt_type','outcome','reason',
                    'returned_meter','returned_timestamp','raw_timestamp','legacy_reading')
            from frappe.utils import get_datetime
            def values(rows):
                return [[get_datetime(r.get(f)).isoformat() if r.get(f) and f in ('pulled_at','returned_timestamp')
                         else str(r.get(f) or '') for f in fields] for r in rows]
            if values(old)!=values(self.get('import_history',[])):
                frappe.throw('Bell Import History is read-only and managed by the importer.')
        if self.import_status == 'Success':
            # Validate before Frappe's Float conversion can turn bad input into zero.
            try:
                if isinstance(self.operating_hours, bool):
                    raise ValueError
                meter_value(self.operating_hours)
                measurement_identity(self.site, self.asset, self.source_measurement_timestamp)
            except ValueError:
                frappe.throw('Successful Bell readings require finite, nonnegative operating hours '
                             'and a valid asset, site and measurement timestamp.')

    def get_valid_dict(self, *args, **kwargs):
        values = super().get_valid_dict(*args, **kwargs)
        # Frappe otherwise serializes a missing Float as 0, inventing a measurement.
        if self.operating_hours is None or self.operating_hours == '':
            values['operating_hours'] = None
        return values

    def before_insert(self):
        if self.import_status!='Success' or self.import_failed:
            self.measurement_identity=None
            return
        meter_value(self.operating_hours)
        stamp=local_datetime(self.source_measurement_timestamp)
        self.measurement_identity=measurement_identity(self.site,self.asset,stamp)
        self.source_measurement_timestamp=stamp
        self.duplicate_of=None
        self.measurement_conflict=0
        if not getattr(self,'expected_identity',None):
            schedules=frappe.get_all('Bell Operating Hours Schedule',
                filters=dict(parent='API Bell Settings',parenttype='API Bell Settings',parentfield='operating_hours_schedule'),
                fields=['site','enabled','day_of_week','shift','shift_start','shift_end','pull_time'],limit_page_length=0)
            self.record_title,slot=measurement_title(self.asset,stamp,self.site,schedules)
            self.shift=slot.get('shift')
            self.shift_date=slot.get('shift_date')
            self.shift_start=slot.get('shift_start')
            self.shift_end=slot.get('shift_end')
        from engineering.controllers.bell_operating_hours import _measurement_duplicate
        if _measurement_duplicate(self.measurement_identity,self.asset,self.site,stamp,self.operating_hours):
            raise frappe.DuplicateEntryError('This Bell measurement already has a canonical record.')
