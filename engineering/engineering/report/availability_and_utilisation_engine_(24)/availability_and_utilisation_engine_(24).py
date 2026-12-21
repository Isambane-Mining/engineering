"""Permission-aware sources and presentation for the independent 24-hour report."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from html import escape

import frappe
from frappe import _
from frappe.utils import getdate, get_datetime, now_datetime

from engineering.controllers import asset_site_history
from engineering.engineering.machine_exclusions import is_pre_use_au_excluded
from engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation import get_shift_timings
from engineering.engineering.report.availability_and_utilisation_engine import availability_and_utilisation_engine as sources

REPORT = 'Availability and Utilisation Engine (24)'
CONFIG = 'Startup and Fatigue spesification'


def check_access():
    if not frappe.get_doc('Report', REPORT).is_permitted() or not frappe.has_permission('Plant Breakdown or Maintenance', 'report'):
        frappe.throw(_('Not permitted to run this report.'), frappe.PermissionError)


def validate_filters(filters):
    f = frappe._dict(filters or {})
    if not f.from_date or not f.to_date:
        frappe.throw(_('From Date and To Date are required.'))
    f.from_date, f.to_date = getdate(f.from_date), getdate(f.to_date)
    if f.from_date > f.to_date:
        frappe.throw(_('From Date must be on or before To Date.'))
    f.formula = f.formula or 'Isambane Formula'
    if f.formula not in FORMULAS:
        frappe.throw(_('Choose Industry Formula or Isambane Formula.'))
    f.isambane_basis = f.get('isambane_basis') or '100% A & U'
    if f.isambane_basis not in ISAMBANE_BASES:
        frappe.throw(_('Choose 85% A & U or 100% A & U.'))
    f.asset_ownership = f.asset_ownership or 'Isambane & Excavo Assets'
    if f.asset_ownership not in ('Isambane & Excavo Assets', 'Supplier Assets', 'All Assets'):
        frappe.throw(_('Invalid asset ownership.'))
    f.machine_scope = f.get('machine_scope') or 'All Machines'
    if f.machine_scope not in ('All Machines', 'Production Machines', 'Spare Machines'):
        frappe.throw(_('Invalid machine filter.'))
    for key in ('sites', 'assets', 'companies', 'exclude_assets'):
        f[key] = sources.parse_multiselect(f.get(key))
    return f


def permitted_sites(selected=()):
    filters = {'name': ['in', selected]} if selected else {}
    sites = frappe.get_list('Location', filters=filters, pluck='name', limit_page_length=0)
    if set(selected) - set(sites):
        frappe.throw(_('One or more selected sites are unavailable or not permitted.'), frappe.PermissionError)
    return sites


def filter_assets_by_scope(assets, spare_assets, machine_scope):
    """Use the original Engine's Asset ID and fleet-number spare classification."""
    spare_assets = {str(value).strip() for value in spare_assets if value}

    if machine_scope == "All Machines":
        return list(assets)

    def is_spare(asset):
        identifiers = {
            str(getattr(asset, "name", "") or "").strip(),
            str(getattr(asset, "asset_name", "") or "").strip(),
        }
        return bool(identifiers & spare_assets)

    if machine_scope == "Spare Machines":
        return [asset for asset in assets if is_spare(asset)]

    return [asset for asset in assets if not is_spare(asset)]



def normalise_machine_identifier(value):
    return " ".join(str(value or "").strip().upper().split())


def filter_assets_by_exclusion(assets, excluded_assets):
    excluded = {
        normalise_machine_identifier(value)
        for value in excluded_assets
        if normalise_machine_identifier(value)
    }

    if not excluded:
        return list(assets)

    result = []
    for asset in assets:
        identifiers = {
            normalise_machine_identifier(getattr(asset, "name", "")),
            normalise_machine_identifier(getattr(asset, "asset_name", "")),
        }
        if not identifiers.intersection(excluded):
            result.append(asset)

    return result


def build_industry_planning_map(planning, from_date, to_date):
    """Attach spare classification from the exact permitted MPP for each day."""
    days = {}
    for plan in planning:
        plan_days = sources.build_planning_map([plan])
        spares = sources.get_spare_swing_assets(
            from_date, to_date, [plan.location], planning_names=[plan.name]
        )
        for key, day in plan_days.items():
            days[key] = dict(day, spare_assets=spares)
    return days


def read_assets(f):

    sites = permitted_sites(f.sites)
    if not sites:
        return [], {}
    planning = sources.get_planning_rows(f.from_date, f.to_date, sites)
    allowed_plans = set(frappe.get_list('Monthly Production Planning',
        filters={'name': ['in', [p.name for p in planning]]}, pluck='name', limit_page_length=0)) if planning else set()
    planning = [p for p in planning if p.name in allowed_plans]
    if not planning:
        return [], {}
    if f.formula == "Industry Formula" and f.machine_scope == "All Machines":
        days = build_industry_planning_map(planning, f.from_date, f.to_date)
    else:
        days = sources.build_planning_map(planning)
    assets = sources.get_assets(planning, f.assets, f.companies, f.asset_ownership, f.from_date, f.to_date)
    allowed_assets = set(frappe.get_list('Asset', filters={'name': ['in', [a.name for a in assets]]},
        pluck='name', limit_page_length=0)) if assets else set()
    assets = [a for a in assets if a.name in allowed_assets and not any(
        is_pre_use_au_excluded(a.location, value) for value in (a.name, a.asset_name))]

    assets = filter_assets_by_exclusion(assets, f.exclude_assets)

    if f.machine_scope != "All Machines":
        spare_assets = sources.get_spare_swing_assets(
            f.from_date, f.to_date, sites
        )
        assets = filter_assets_by_scope(
            assets, spare_assets, f.machine_scope
        )

    return assets, days


def read_pbm(f, assets, include_maintenance=False):
    # Use get_list so the details are subject to the viewer's PBM permissions.
    start = datetime.combine(f.from_date, time(6))
    end = datetime.combine(f.to_date + timedelta(days=1), time(6))
    downtime_type = ['in', ['Breakdown', 'Planned Maintenance']] if include_maintenance else 'Breakdown'
    return frappe.get_list('Plant Breakdown or Maintenance', filters={
        'docstatus': ['<', 2], 'location': ['in', sorted({a.location for a in assets})],
        'asset_name': ['in', sorted({a.asset_name for a in assets} | {a.name for a in assets})],
        'exclude_from_au': 0, 'downtime_type': downtime_type,
        'breakdown_start_datetime': ['<', end]},
        or_filters=[['resolved_datetime', '>=', start], ['resolved_datetime', 'is', 'not set']],
        fields=['asset_name', 'location', 'downtime_type', 'breakdown_start_datetime',
                'resolved_datetime', 'breakdown_reason', 'failure_classification'],
        limit_page_length=0)


def read_sources(f):
    assets, days = read_assets(f)
    if not assets:
        return [], days, {}, [], {}
    sites = sorted({a.location for a in assets})
    preuse = read_preuse(f, sites, assets)
    pbm = read_pbm(f, assets, include_maintenance=True)
    configurations = frappe.get_all(
        CONFIG, filters={"site": ["in", sites]},
        fields=["site", "shift", "day_type", "industry_calculation_hours"],
    )
    calculation_hours = {
        (row.site, row.shift, row.day_type): row.industry_calculation_hours
        for row in configurations
    }
    return assets, days, preuse, pbm, calculation_hours


def read_preuse(f, sites, assets):
    """Same parent/child/meter source and last-record-per-shift policy as the engine.

    Parent reads enforce permissions; child records inherit those permissions.
    No 18-hour validation or legacy denominator is used here.
    """
    parents = frappe.get_list('Pre-Use Hours', filters={'docstatus': ['<', 2],
        'location': ['in', sites], 'shift_date': ['between', [f.from_date, f.to_date]]},
        fields=['name', 'location', 'shift_date', 'shift'], order_by='shift_date, name', limit_page_length=0)
    if not parents:
        return {}
    children = frappe.get_all('Pre-use Assets', filters={'parent': ['in', [p.name for p in parents]],
        'parenttype': 'Pre-Use Hours', 'parentfield': 'pre_use_assets'},
        fields=['parent', 'idx', 'plant_no', 'asset_name', 'eng_hrs_start', 'eng_hrs_end'], order_by='idx')
    by_parent = defaultdict(list)
    for row in children:
        by_parent[row.parent].append(row)
    fleets = {a.name: a.asset_name for a in assets}
    result = {}
    for p in parents:
        for row in by_parent[p.name]:
            fleet = (row.plant_no or '').strip() or fleets.get(row.asset_name)
            if fleet:
                result[(p.location, str(p.shift_date), p.shift, fleet)] = row
    return result


def industry_shift_hours(planning, site, day, shift, duration, configurations):
    """Actual MPP determines whether a shift runs; specification sets duration."""
    planned = float(planning.get("shift_" + shift.lower() + "_hours") or 0)
    if planned <= 0:
        return 0.0
    configured = float(configurations.get((site, shift, day_type(day, ()))) or 0)
    if not 0 <= configured <= duration:
        frappe.throw(_("Invalid Industry Calculation Hours for {0}, {1}, {2}.").format(
            site, shift, day))
    return configured or duration


def index_pbm(pbm):
    downtime = defaultdict(list)
    clock = now_datetime()
    for row in pbm:
        start = get_datetime(row.breakdown_start_datetime)
        end = get_datetime(row.resolved_datetime) if row.resolved_datetime else clock
        if end > start:
            downtime[(row.location, str(row.asset_name).strip())].append(
                (row.downtime_type, start, end, row)
            )
    return downtime


def asset_pbm(downtime, asset):
    intervals = downtime.get((asset.location, asset.asset_name), [])
    if asset.name != asset.asset_name:
        intervals = intervals + downtime.get((asset.location, asset.name), [])
    return intervals


def breakdown_notes(intervals, start, end):
    overlapping = sorted(
        (first, str(row.get('breakdown_reason') or '').strip(),
         str(row.get('failure_classification') or '').strip())
        for kind, first, last, row in intervals
        if kind == "Breakdown" and first < end and last > start
    )
    return list(dict.fromkeys((reason, classification) for _, reason, classification in overlapping
                              if reason or classification))


def show_breakdown_notes(atoms):
    notes = [pair for atom in atoms for pair in atom.get('breakdown_notes', [])]
    return {
        'breakdown_reason': ' | '.join(dict.fromkeys(reason for reason, _ in notes if reason)),
        'breakdown_classification': ' | '.join(dict.fromkeys(label for _, label in notes if label)),
    }


def shift_downtime_hours(intervals, start, end):
    breakdown = hours(
        (
            (max(first, start) - start).total_seconds() / 3600,
            (min(last, end) - start).total_seconds() / 3600,
        )
        for kind, first, last, _ in intervals
        if kind == "Breakdown" and first < end and last > start
    )
    maintenance = sum(
        max(0, (min(last, end) - max(first, start)).total_seconds() / 3600)
        for kind, first, last, _ in intervals
        if kind == "Planned Maintenance"
    )
    return breakdown, maintenance


def build_rows(f, assets, days, preuse, pbm, configurations=None):
    """Industry calculations are performed independently per scheduled shift."""
    configurations = configurations or {}
    warnings = set()
    downtime = index_pbm(pbm)

    shift_work = defaultdict(float)
    observed_shifts = defaultdict(set)

    for (site, day, shift, fleet), reading in preuse.items():
        observed_shifts[(site, day, fleet)].add(shift)
        first = reading.get("eng_hrs_start")
        last = reading.get("eng_hrs_end")

        if first is not None and last is not None and float(last) >= float(first):
            shift_work[(site, day, fleet, shift)] += float(last) - float(first)
        else:
            warnings.add(_("Invalid or incomplete meter readings excluded from recorded working hours."))

    shift_rows = []

    for asset in assets:
        day = f.from_date

        while day <= f.to_date:
            key = (asset.location, str(day), asset.asset_name)
            planning = days.get((asset.location, str(day)))

            if planning is not None:
                intervals = asset_pbm(downtime, asset)

                system = planning.get("shift_system") or ""
                canonical_system = {
                    "2x12hour": "2x12Hour",
                    "3x8hour": "3x8Hour",
                }.get(system.strip().lower(), system)

                shifts = set(sources.get_shifts(system)) | observed_shifts[key]

                # Spare status comes from this site's plan for this date.
                machine_scope = f.get("machine_scope", "All Machines")
                is_spare_swing_unit = machine_scope == "Spare Machines" or (
                    machine_scope == "All Machines"
                    and any(str(value).strip() in planning.get("spare_assets", ())
                            for value in (asset.name, asset.asset_name))
                )
                day_rows = []
                for shift in sorted(shifts):
                    # a moved machine counts at the site it was at when the shift started
                    if not asset_site_history.at_site(asset, system, shift, day):
                        continue

                    start, end = get_shift_timings(canonical_system, shift, str(day))

                    if not start or not end or end <= start:
                        frappe.throw(_(
                            "Cannot calculate Industry shift hours for {0} on {1}. "
                            "Shift timings are unavailable for shift system {2}."
                        ).format(shift, day, system or _("not configured")))

                    shift_hours = (end - start).total_seconds() / 3600
                    use_hours = industry_shift_hours(
                        planning, asset.location, day, shift, shift_hours, configurations,
                    )
                    if not use_hours:
                        continue

                    # Availability uses the whole shift; Use of Availability
                    # still clips downtime to the configured calculation window.
                    breakdown, maintenance = shift_downtime_hours(intervals, start, end)
                    use_downtime = (
                        breakdown + maintenance if use_hours == shift_hours else
                        sum(shift_downtime_hours(intervals, start, start + timedelta(hours=use_hours)))
                    )
                    row = calculate_shift(
                        working=shift_work[(asset.location, str(day), asset.asset_name, shift)],
                        breakdown=breakdown,
                        planned_maintenance=maintenance,
                        shift_hours=shift_hours,
                        use_calculation_hours=use_hours,
                        use_downtime_hours=use_downtime,
                    )
                    working = row["working_hours"]

                    row.update(
                        site=asset.location,
                        is_spare_swing_unit=is_spare_swing_unit,
                        asset_type=asset.asset_category,
                        fleet_number=asset.asset_name,
                        shift_date=str(day),
                        shift=shift,
                        is_atomic=True,
                        breakdown_notes=breakdown_notes(intervals, start, end),
                    )

                    if row.get("working_hours_anomaly"):
                        warning = _(
                            "{0} / {1} / {2}: recorded Working Hours exceed scheduled Shift Hours. "
                            "Recorded hours are preserved; calculation hours are capped per shift."
                        ).format(asset.location, asset.asset_name, shift)
                        row["performance_warning"] = warning
                        warnings.add(warning)
                    elif row.get("use_of_availability_inconsistent"):
                        warning = _(
                            "{0} / {1} / {2}: Working Hours exceed the hours available for Use of Availability. "
                            "Check the meter readings, downtime and Industry Calculation Hours."
                        ).format(asset.location, asset.asset_name, shift)
                        row["performance_warning"] = warning
                        warnings.add(warning)

                    if machine_scope == "All Machines" and is_spare_swing_unit and working == 0:
                        # Scope Use of Availability to each shift; physical availability stays intact.
                        row["use_of_availability_available"] = 0.0
                        row["use_of_availability_working_hours"] = 0.0
                        row["use_of_availability_percent"] = None
                        row["use_of_availability_excluded"] = True

                    day_rows.append(row)

                if (machine_scope == "All Machines"
                        and is_spare_swing_unit
                        and not any(row["working_hours"] > 0 for row in day_rows)):
                    for row in day_rows:
                        # Keep the separate scheduled-hours measure on its existing day basis.
                        row["utilisation_available"] = 0.0
                        row["utilisation_percent"] = None
                        row["utilisation_excluded"] = True

                shift_rows.extend(day_rows)

            day += timedelta(days=1)

    return build_report_tree(shift_rows, f.formula), sorted(warnings)

def build_isambane_rows(f):
    """Read the original Engine shifts, including its exact basis and exceptions."""
    assets, days = read_assets(f)
    if not assets:
        return build_report_tree([], 'Isambane Formula', f.isambane_basis), []
    engine_filters = frappe._dict(from_date=f.from_date, to_date=f.to_date,
        locations=sorted({a.location for a in assets}), assets=[a.name for a in assets],
        companies=f.companies, asset_ownership=f.asset_ownership,
        free_hours=0, production_machines_only=0,
        au_calculation='Isambane A&U Calculation', au_percentage_basis=f.isambane_basis)
    engine_rows = sources.get_data(engine_filters)
    allowed = {(a.location, a.asset_name): a for a in assets}
    downtime = index_pbm(read_pbm(f, assets))
    atoms = []
    for row in engine_rows:
        if row.get('indent') != 3:
            continue
        site = row.get('location')
        asset = allowed.get((site, row.get('asset_name')))
        if not asset:
            continue
        day, shift = str(row.get('shift_date')), row.get('shift')
        system = (days.get((site, day), {}).get('shift_system') or '').strip().lower()
        notes = []
        if (system, shift) in asset_site_history.SHIFT_STARTS:
            start, end, _window_site = asset_site_history.shift_window(system, shift, getdate(day), site)
            notes = breakdown_notes(asset_pbm(downtime, asset), start, end)
        atom = engine_values(row)
        atom.update(site=site, fleet_number=row.get('asset_name'),
                    asset_type=row.get('asset_category'), shift_date=day,
                    shift=shift, is_atomic=True, engine_shift=dict(row), breakdown_notes=notes)
        atoms.append(atom)
    warnings = []
    if any(row['engine_shift'].get('invalid_pre_use') for row in atoms):
        warnings.append(_('Original Engine Pre-Use integrity exclusions apply; invalid shifts are excluded from its summaries.'))
    return build_report_tree(atoms, 'Isambane Formula', f.isambane_basis), warnings


def engine_values(row):
    """Presentation mapping only; percentages already use the Engine's basis."""
    return dict(total_hours=row.get('required_hours'), breakdown_hours=row.get('breakdown_hours'),
        planned_maintenance_hours=row.get('planned_maintenance_hours'), working_hours=row.get('work_hours'),
        availability_available=row.get('availability_available_hours'),
        utilisation_available=row.get('utilisation_available_hours'),
        availability_percent=ratio(row.get('availability_percentage'), 100),
        utilisation_percent=ratio(row.get('utilisation_percentage'), 100))


def build_report_tree(atoms, formula="Industry Formula", isambane_basis="100% A & U"):
    """Build category/date/machine/shift tree from atomic shift records."""
    industry = formula == "Industry Formula"
    grouped = defaultdict(list)
    inputs = []

    for atom in atoms:
        category = atom.get("asset_type") or ""
        day = str(atom.get("shift_date"))
        machine = str(atom.get("fleet_number") or "") + "\\x1f" + str(atom.get("site") or "")

        for key in [(category,), (category, day), (category, day, machine)]:
            grouped[key].append(atom)

        if industry:
            inputs.append(dict(
                asset_category=category,
                shift_date=day,
                asset_name=machine,
                location=atom.get("site"),
                shift=atom.get("shift"),
                au24_atom=atom,
                indent=3,
            ))
        else:
            inputs.append(dict(atom["engine_shift"], asset_name=machine, au24_atom=atom))

    skeleton = sources.build_tree_rows(inputs)
    result = []

    for source in skeleton:
        indent = source["indent"]
        atom = source.get("au24_atom")

        if indent < 3:
            key = (source.get("asset_category") or "",)

            if indent >= 1:
                key += (str(source.get("shift_date")),)
            if indent == 2:
                key += (source.get("asset_name"),)

            children = grouped[key]

            if industry:
                row = total_row(children)
            else:
                summary = sources.build_summary_row(
                    [a["engine_shift"] for a in children], indent=indent
                )
                sources.apply_au_percentage_basis([summary], isambane_basis)
                row = engine_values(summary)

            identity = children[0]

        else:
            identity = atom
            row = dict(atom)

            if not industry:
                row["excluded_shift"] = bool(atom["engine_shift"].get("invalid_pre_use"))

        row.update(
            indent=indent,
            is_total_row=False,
            formula=formula,
            isambane_basis=isambane_basis,
            asset_type=identity.get("asset_type"),
            site=identity.get("site"),
            shift_date=identity.get("shift_date") if indent else None,
            fleet_number=identity.get("fleet_number") if indent >= 2 else None,
            is_atomic=indent == 3,
        )

        if indent == 0:
            row["asset"] = identity.get("asset_type") or _("Uncategorised")
        elif indent == 1:
            row["asset"] = str(identity.get("shift_date"))
        elif indent == 2:
            row["asset"] = identity.get("fleet_number")
            scope_source = identity if industry else identity["engine_shift"]
            if "is_spare_swing_unit" in scope_source:
                row["is_spare_swing_unit"] = bool(scope_source["is_spare_swing_unit"])
            row.update(show_breakdown_notes(children))
            if industry:
                row["shift_details"] = [
                    {"shift": child.get("shift")} for child in children
                ]
        else:
            row["asset"] = source.get("shift") or _("Shift not recorded")
            row["shift"] = source.get("shift")
            row.update(show_breakdown_notes([atom]))

        result.append(row)

    if industry:
        bottom = total_row(atoms)
    else:
        summary = sources.build_summary_row(
            [a["engine_shift"] for a in atoms], indent=0
        )
        sources.apply_au_percentage_basis([summary], isambane_basis)
        bottom = dict(
            engine_values(summary),
            asset="Total / Average",
            is_total_row=True,
            formula=formula,
            isambane_basis=isambane_basis,
        )

    bottom["indent"] = 0
    result.append(bottom)
    return result

def get_columns(formula='Industry Formula'):
    industry = formula == 'Industry Formula'
    specifications = [('Asset', 'asset', 'Data', 245),
        ('Asset Type', 'asset_type', 'Data', 120), ('Shift Hours (h)' if industry else 'Total Hours (24h)', 'total_hours', 'Float', 135),
        ('Raw Breakdowns (h)' if industry else 'Breakdowns (h)', 'breakdown_hours', 'Float', 135),
        ('Raw Planned Maintenance (h)' if industry else 'Planned Maintenance (h)', 'planned_maintenance_hours', 'Float', 175),
        ('Working Hours (h)', 'working_hours', 'Float', 150),
        ('Availability Available (h)', 'availability_available', 'Float', 185),
        ('Availability (%)', 'availability_percent', 'Percent', 140),
        ]
    if industry:
        specifications += [
            ('Use of Availability Available Hours (h)', 'use_of_availability_available', 'Float', 200),
            ('Use of Availability (%)', 'use_of_availability_percent', 'Percent', 170),
            ('Utilisation Available (Utilisation) (h)', 'utilisation_available', 'Float', 185),
            ('Utilisation (%)', 'utilisation_percent', 'Percent', 140)]
    else:
        specifications += [('Utilisation Available (h)', 'utilisation_available', 'Float', 185),
                           ('Utilisation (%)', 'utilisation_percent', 'Percent', 140)]
    columns = [dict(label=_(label), fieldname=key, fieldtype=kind, width=width, precision=2) for label, key, kind, width in specifications]
    columns += [
        dict(label=_('Breakdown Reason'), fieldname='breakdown_reason', fieldtype='Data', width=220),
        dict(label=_('Breakdown Classification'), fieldname='breakdown_classification', fieldtype='Data', width=190),
    ]
    if not industry:
        columns[2]['label'] = _('Required Hours (h)')
    return columns


def execute(filters=None):
    check_access()
    f = validate_filters(filters)
    if f.formula == 'Industry Formula':
        rows, warnings = build_rows(f, *read_sources(f))
        notes = [_('Industry: exclude zero-planned MPP shifts. Availability uses the full shift less raw breakdowns and planned maintenance. Use of Availability divides working hours by configured Industry Calculation Hours less downtime within that window, falling back to the normal shift duration if unset. Idle spare shifts under All Machines and shifts with no positive denominator do not contribute to Use of Availability. Totals divide summed eligible working hours by summed available-to-use hours.')]
    else:
        rows, warnings = build_isambane_rows(f)
        notes = [_('Isambane: original Engine Required Hours, PBM startup/fatigue exclusions, Pre-Use status/integrity rules and Sunday handling. MAX/MIN formulas run per shift before summing. Safety, Fatigue and Tramming columns are not separate deductions.')]
        notes.append(_('Calculation basis: {0}; original Engine percentage scaling and rounding apply; hours remain unchanged.').format(f.isambane_basis))
    if f.formula in TARGETS:
        availability_target, utilisation_target = TARGETS[f.formula]
        notes.append(_('Reference targets only: Availability {0}; Utilisation {1}. Targets do not scale results.').format(
            format(availability_target, '.0%'), format(utilisation_target, '.0%')))
    notes.append(_('Tree: category, date, machine, shift. Industry and Isambane calculations are performed per shift. Parent totals sum the underlying shift hours. Collapsing a branch does not remove its data from totals.'))
    notes.append(_('Decimal ratios are formatted as percentages; totals divide summed underlying hours. A dash means unavailable or a zero denominator. The configuration dialog shows Industry Calculation Hours; Isambane calculations are unchanged.'))
    message = None  # Suppress the long report-wide message block.
    return get_columns(f.formula), rows, message, None, None, True


@frappe.whitelist()
def get_formula_targets():
    """Expose existing reference targets to the report UI without changing results."""
    check_access()
    return {formula: dict(availability=values[0], utilisation=values[1])
            for formula, values in TARGETS.items()}


@frappe.whitelist()
def get_filtered_total(rows, formula='Industry Formula', isambane_basis='100% A & U'):
    """Summarise the browser's visible rows with the canonical weighted rules.

    This permission-checked, read-only operation performs no source queries or writes.
    """
    check_access()
    if formula not in FORMULAS or isambane_basis not in ISAMBANE_BASES:
        frappe.throw(_('Invalid formula or calculation basis.'))
    rows = frappe.parse_json(rows)
    if any('indent' in row for row in rows):
        # Keep existing callers safe if they pass a tree instead of a flat list.
        return build_report_tree([row for row in rows if row.get('is_atomic')], formula, isambane_basis)[-1]
    return total_row([row for row in rows if not row.get('is_total_row')], formula, isambane_basis)


@frappe.whitelist()
def get_filtered_tree(rows, formula='Industry Formula', isambane_basis='100% A & U'):
    """Rebuild matching ancestors, subtotals and bottom total from atomic rows."""
    check_access()
    if formula not in FORMULAS or isambane_basis not in ISAMBANE_BASES:
        frappe.throw(_('Invalid formula or calculation basis.'))
    atoms = [row for row in frappe.parse_json(rows) if row.get('is_atomic') and not row.get('is_total_row')]
    return build_report_tree(atoms, formula, isambane_basis)


@frappe.whitelist()
def get_site_configurations(sites=None):
    """Read existing site/shift/day-type startup and fatigue records."""
    check_access()
    selected = sources.parse_multiselect(sites)
    allowed_sites = permitted_sites(selected)

    if not allowed_sites:
        return []

    return frappe.get_list(
        CONFIG,
        filters={"site": ["in", allowed_sites]},
        fields=[
            "site",
            "shift",
            "day_type",
            "startup_start",
            "startup_end",
            "fatigue_start",
            "fatigue_end",
            "planned_work_hours",
            "industry_calculation_hours",
        ],
        order_by="site asc, day_type asc, shift asc",
        limit_page_length=0,
    )


# AU24 CALCULATION LOGIC - kept in the report controller.
FORMULAS = ('Industry Formula', 'Isambane Formula')
ISAMBANE_BASES = ('85% A & U', '100% A & U')
TARGETS = {'Industry Formula': (0.85, 0.75), 'Isambane Formula': (0.85, 0.85)}
DAY_TYPES = ('Weekday', 'Saturday', 'Sunday', 'Holiday')
WINDOWS = ('safety_meeting', 'fatigue', 'tramming_out')
HOUR_FIELDS = ('total_hours', 'breakdown_hours', 'planned_maintenance_hours',
               'safety_meeting_hours', 'fatigue_hours', 'tramming_out_hours',
               'availability_available', 'utilisation_available', 'working_hours',
               'use_of_availability_available', 'effective_working_hours')


def merge(intervals):
    result = []
    for start, end in sorted((max(0, s), min(24, e)) for s, e in intervals if e > s):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def hours(intervals):
    return sum(end - start for start, end in merge(intervals))


def window(start, end):
    if not start and not end:
        return []
    if not start or not end:
        raise ValueError('Both start and end times are required')
    def minutes(value):
        h, m = map(int, value.split(':'))
        if not 0 <= h < 24 or m not in (0, 15, 30, 45):
            raise ValueError('Times must be in 15-minute intervals')
        return h * 60 + m
    first, last = minutes(start), minutes(end)
    duration = (last - first) % 1440 / 60
    offset = (first - 360) % 1440 / 60
    # A time window belongs to the operational day; retain both pieces if it
    # crosses its 06:00 boundary rather than losing the early-morning tail.
    return merge([(offset, min(24, offset + duration)), (0, max(0, offset + duration - 24))])


def day_type(day, holidays):
    if day in holidays:
        return 'Holiday'
    return {5: 'Saturday', 6: 'Sunday'}.get(day.weekday(), 'Weekday')


def ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator is not None and denominator > 0 else None



INDUSTRY_SHIFT_HOURS = 12.0


def calculate_shift(working=0, breakdown=0, planned_maintenance=0,
                    shift_hours=INDUSTRY_SHIFT_HOURS, *, use_calculation_hours=None,
                    use_downtime_hours=None):
    """Use separate full-shift and Industry calculation-hour bases."""
    shift_hours = float(shift_hours)
    working = float(working)
    effective_working = min(working, shift_hours)
    breakdown = float(breakdown)
    planned_maintenance = float(planned_maintenance)

    available = shift_hours - breakdown - planned_maintenance
    use_hours = shift_hours if use_calculation_hours is None else float(use_calculation_hours)
    use_downtime = breakdown + planned_maintenance if use_downtime_hours is None else float(use_downtime_hours)
    use_available = max(0.0, use_hours - use_downtime)
    use_working = effective_working if use_available > 0 else 0.0
    scheduled_working = min(working, use_hours)

    result = dict.fromkeys(HOUR_FIELDS, 0.0)
    result.update(
        total_hours=shift_hours,
        breakdown_hours=breakdown,
        planned_maintenance_hours=planned_maintenance,
        working_hours=working,
        effective_working_hours=effective_working,
        working_hours_anomaly=working > shift_hours,
        availability_available=available,
        utilisation_available=use_hours,
        scheduled_utilisation_working_hours=scheduled_working,
        use_of_availability_available=use_available,
        use_of_availability_working_hours=use_working,
        formula="Industry Formula",
    )

    result["availability_percent"] = ratio(available, shift_hours)
    result["use_of_availability_percent"] = ratio(use_working, use_available)
    result["utilisation_percent"] = ratio(scheduled_working, use_hours)

    result["use_of_availability_inconsistent"] = result["working_hours_anomaly"] or effective_working > use_available + 1e-9
    result["utilisation_inconsistent"] = (
        result["working_hours_anomaly"]
    )

    return result


def total_row(rows, formula='Industry Formula', isambane_basis='100% A & U'):
    result = {'asset': 'Total / Average', 'is_total_row': True,
              'formula': formula, 'isambane_basis': isambane_basis}
    for field in HOUR_FIELDS:
        if formula != 'Industry Formula' and field == 'effective_working_hours':
            continue
        values = [row.get(field) for row in rows]
        result[field] = None if any(v is None for v in values) else sum(values)
    if formula == 'Industry Formula':
        result['working_hours'] = result['effective_working_hours']
        result['use_of_availability_excluded'] = bool(rows) and all(
            row.get('use_of_availability_excluded') for row in rows
        )
        result['utilisation_excluded'] = bool(rows) and all(
            row.get('utilisation_excluded') for row in rows
        )
    result['availability_percent'] = ratio(result['availability_available'], result['total_hours'])
    result['utilisation_percent'] = ratio(result['working_hours'], result['utilisation_available'])
    if formula == 'Industry Formula':
        # Older prepared rows have neither of these dedicated numerators.
        use_working = sum(row.get('use_of_availability_working_hours', row.get('effective_working_hours') or 0) for row in rows)
        scheduled_working = sum(row.get('scheduled_utilisation_working_hours', row.get('effective_working_hours') or 0) for row in rows)
        result['use_of_availability_working_hours'] = use_working
        result['scheduled_utilisation_working_hours'] = scheduled_working
        result['use_of_availability_percent'] = ratio(use_working, result['use_of_availability_available'])
        result['utilisation_percent'] = ratio(scheduled_working, result['utilisation_available'])
    else:
        percentages = dict(availability_percentage=None if result['availability_percent'] is None else result['availability_percent'] * 100,
                           utilisation_percentage=None if result['utilisation_percent'] is None else result['utilisation_percent'] * 100)
        sources.round_engine_row(percentages)
        sources.apply_au_percentage_basis([percentages], isambane_basis)
        result['availability_percent'] = ratio(percentages['availability_percentage'], 100)
        result['utilisation_percent'] = ratio(percentages['utilisation_percentage'], 100)
    return result
