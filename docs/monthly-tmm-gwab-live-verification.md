# GWAB verification after deployment — read only

For the operator after the reviewed LAB changes have been pushed and deployed.
This checklist does not deploy anything. Do not edit/save Assets, planning,
Pre-Use records or actions, import data, run migrations or restart services as
part of verification. Use an authorised account with source read and presentation
print permissions. Leave any unsaved actions untouched; use a clean session if
necessary. Record the deployed revision, verification time and account role.

## 1. Establish the three MPP intervals

Read GWAB's non-cancelled Monthly Production Planning records with end dates in
September, October and November **2026**. Record each plan name and exact inclusive
start/end dates below; do not substitute calendar months or another site's dates.
Check duplicate, conflicting, inverted or overlapping intervals. Missing/conflicting
selected plans should block Monthly/export; record the blocker rather than creating
a plan. Missing earlier periods should display N/A.

| Reporting month | MPP name(s) | Exact start | Exact end | Planning warnings/blockers |
|---|---|---|---|---|
| September 2026 | | | | |
| October 2026 | | | | |
| November 2026 | | | | |

## 2. Compare Daily, Monthly and a fresh presentation

1. Reload the ERP page after deployment. Select GWAB and November 2026 in Monthly
   TMM Assurance. Its availability graph should contain the three MPP periods
   above. Confirm Drills and FELs are absent from the graph and tabs, and Water
   Bowsers and TLBs remain visible even when N/A. Check another site still retains
   Drills and FELs. All eight GWAB equipment groups should remain available.
2. In Daily A&U Engine Dashboard select GWAB, the exact first MPP start/end,
   **100% A & U**, **Production Machines**, **All Assets**.
   Remove extra machine/company filters. Read the **production category cards**
   separately in the Isambane & Excavo and Suppliers sections. Do not use Swing/Spare cards, a combined-hours fleet
   summary, or utilisation instead of availability. Repeat
   with the other two exact MPP intervals.
3. Record each ownership category's raw production Engine availability and Daily
   displayed value. For Monthly, cap each ownership value at 100%, discard values
   that are missing or not positive, then average the remaining ownership values
   equally. Use the one positive value if only one qualifies; show N/A if neither
   qualifies. Do not weight by fleet size, required hours or number of shifts,
   and do not cap individual shifts. Inspect Monthly's read-only `get_report`
   response in browser Network tools: `months` gives exact dates; each group's
   `availability_raw` array contains both ownership values per MPP, while
   `availability` contains the single calculated mean. Compare each raw ownership
   value with the corresponding Daily production summary, then compare the
   calculated mean with Monthly, chart and workbook. Zero stays recorded in raw
   diagnostics but is excluded from the Monthly mean.
4. Download a **fresh** PowerPoint using Monthly's Download Presentation button
   in the clean session. Check the filename, GWAB/month heading, exact MPP dates
   and All Assets / Production Machines / 100% A & U label. Open it in
   PowerPoint or LibreOffice. Dozers must be on the first availability slide.
   Drills and FELs must be absent from availability, Pareto, detail and action
   slides; Water Bowsers and TLBs must remain present, with explicit N/A where
   data is missing. Inspect both availability slides and every month's series.
5. Use chart **Edit Data** to inspect the embedded workbook without saving changes.
   Confirm each category/month cell equals Monthly's shared `availability` value
   and the native chart cache agrees. If neither ownership is positive, cells must be blank/gaps with an N/A
   explanation, not numeric zero. Raw zeroes must remain visible in diagnostics. Axes should span 0–100%. Confirm charts remain editable.
   Close without saving.
6. If an individual September/October report is also needed, select that month,
   repeat the fresh download and compare its selected-month series against the
   corresponding Daily interval. Earlier missing MPP periods must remain N/A.

Record one row for **each visible equipment group and each of the three periods**:

| MPP/month | Group | Daily in-house raw/display | Daily Suppliers raw/display | Monthly raw by ownership | Monthly positive mean | PPTX chart | Workbook | Result/evidence |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

Keep screenshots of Daily filters/cards, the Monthly graph and presentation
slides, plus the fresh filename. Record mismatches and missing-data reasons;
do not change data to force parity. Existing completed-month, submission due-date,
print permissions and save-before-download policies should remain unchanged.

## 3. Trace missing Water Bowser and TLB values

For each affected month and machine, stop at and record the first failed boundary;
continue where useful to distinguish multiple missing inputs. Stored A&U rows
alone do not establish Engine eligibility.

| Boundary | Read-only check and evidence |
|---|---|
| Asset identity/category | Read the actual Asset ID, machine name, location and configured category. Location must be GWAB; categories must map from `Water Bowser` to Water Bowsers or `TLB` to TLBs. Record blank/unsupported categories and identifier mismatches; do not rename records. |
| Submission | Engine requires a submitted Asset (`docstatus = 1`) and a non-blank machine name. Record draft/cancelled Assets separately. MPP eligibility is non-cancelled (`docstatus < 2`); do not apply the Asset submission rule to MPP. |
| Ownership | Audit ownership separately: Isambane & Excavo scope accepts Company-owned or blank-owner Assets; Suppliers scope accepts Supplier/Customer Assets. Both positive production summaries now contribute to Monthly All Assets. |
| Fleet assignment | Inspect the period's MPP fleet links and Daily/Engine machine details. Record the resolved `is_spare_swing_unit` flag and reason. Production requires false/0. Engine derives spare assignments from MPP Excavator Truck Link and Dozers Planned records and resolves Asset IDs/names; use that result, not an assumed spare rule for support categories. Check overlapping plans and any configured machine exclusions. |
| Engine shifts | Run/read Daily for this exact site, each ownership and date interval and inspect machine/shift details, or inspect the existing Engine report with equivalent filters. Count source shifts and production shifts per machine/date/shift. No eligible Engine shifts means no value for that ownership even if historical stored A&U records exist; check the other ownership before deciding Monthly N/A. Review planning coverage, machine exclusions and missing/invalid Pre-Use details. |
| Integrity | Record `invalid_pre_use` and its reason. Daily summaries exclude those rows. Reconciliation warnings/`invalid_au` flags alone do not necessarily exclude a shift; follow the Engine's actual validity rules and retain warnings as evidence. |
| Required hours | On the same valid production shifts, sum `required_hours` and `availability_available_hours`. Trace required hours back to Monthly Production Days, producing dates, shift system, required-hours exceptions and Pre-Use status (including statuses 3/6), as applicable. Record each zero or missing denominator cause. Do not infer requirements from elapsed/calendar hours. |
| Result | For each ownership, no valid rows or no positive total required hours means no valid ownership percentage. Zero availability stays raw zero. Cap the two category percentages at 100%, average only positives equally, and show Monthly N/A if neither is positive. Compare the shared result across ERP, chart and workbook again. |

## LAB evidence and limits

The December 2026 LAB check found GWAB planning and stored A&U data through
23 August 2026, with an August MPP of 20 July–23 August. September–November
2026 plans were absent in LAB. This does not establish live readiness; read the
actual deployed site's records using the steps above. No live checks are performed
or implied by this document.
