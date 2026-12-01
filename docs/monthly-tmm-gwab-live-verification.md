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
   **100% A & U**, **Production Machines**, **Isambane & Excavo Assets**.
   Remove extra machine/company filters. Read the **production category cards**
   in the Isambane & Excavo section. Do not use Supplier cards, a combined fleet
   summary, an average of cards, or utilisation instead of availability. Repeat
   with the other two exact MPP intervals.
3. Record each category's raw production Engine availability and displayed value.
   The aggregate uses the Engine's integrity-valid production rows and summed
   availability/required hours. Apply the Daily card's 0–100% bounds only after
   aggregation. Do not cap individual shifts or use stored-hour percentages.
   Inspect Monthly's read-only `get_report` response in browser Network tools:
   `months` gives the exact dates; each group's `availability_raw` and
   `availability` arrays are in that order. Compare raw-to-raw and bounded-to-bounded.
   For numerical data, compare display values at one decimal and underlying
   values at Engine precision. A raw value above 100% should remain diagnostic
   while the shared report/chart value is 100%.
4. Download a **fresh** PowerPoint using Monthly's Download Presentation button
   in the clean session. Check the filename, GWAB/month heading, exact MPP dates
   and Isambane & Excavo Production Machines / 100% A & U label. Open it in
   PowerPoint or LibreOffice. Dozers must be on the first availability slide.
   Drills and FELs must be absent from availability, Pareto, detail and action
   slides; Water Bowsers and TLBs must remain present, with explicit N/A where
   data is missing. Inspect both availability slides and every month's series.
5. Use chart **Edit Data** to inspect the embedded workbook without saving changes.
   Confirm each category/month cell equals Monthly's shared `availability` value
   and the native chart cache agrees. Missing values must be blank cells/gaps
   with an N/A explanation, not numeric zero; measured zero must be a numeric
   zero and display 0.0%. Axes should span 0–100%. Confirm charts remain editable.
   Close without saving.
6. If an individual September/October report is also needed, select that month,
   repeat the fresh download and compare its selected-month series against the
   corresponding Daily interval. Earlier missing MPP periods must remain N/A.

Record one row for **each visible equipment group and each of the three periods**:

| MPP/month | Group | Daily raw | Daily displayed | Monthly raw | Monthly shared/displayed | PPTX chart | Workbook | Result/evidence |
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
| Ownership | Isambane & Excavo scope accepts Company-owned or blank-owner Assets; Supplier/Customer assets belong outside this scope. Compare Supplier cards only to explain exclusion, never to populate Monthly's in-house values. |
| Fleet assignment | Inspect the period's MPP fleet links and Daily/Engine machine details. Record the resolved `is_spare_swing_unit` flag and reason. Production requires false/0. Engine derives spare assignments from MPP Excavator Truck Link and Dozers Planned records and resolves Asset IDs/names; use that result, not an assumed spare rule for support categories. Check overlapping plans and any configured machine exclusions. |
| Engine shifts | Run/read Daily for this exact site, ownership and date interval and inspect machine/shift details, or inspect the existing Engine report with equivalent filters. Count source shifts and production shifts per machine/date/shift. No eligible Engine shifts means N/A even if historical stored A&U records exist. Review planning coverage, machine exclusions and missing/invalid Pre-Use details. |
| Integrity | Record `invalid_pre_use` and its reason. Daily summaries exclude those rows. Reconciliation warnings/`invalid_au` flags alone do not necessarily exclude a shift; follow the Engine's actual validity rules and retain warnings as evidence. |
| Required hours | On the same valid production shifts, sum `required_hours` and `availability_available_hours`. Trace required hours back to Monthly Production Days, producing dates, shift system, required-hours exceptions and Pre-Use status (including statuses 3/6), as applicable. Record each zero or missing denominator cause. Do not infer requirements from elapsed/calendar hours. |
| Result | No valid rows or no positive total required hours means N/A. Positive required hours with zero availability hours means a genuine 0%. Otherwise use the production Engine category summary, then apply 0–100% display bounds. Compare all three consumers and workbook again. |

## LAB evidence and limits

The December 2026 LAB check found GWAB planning and stored A&U data through
23 August 2026, with an August MPP of 20 July–23 August. September–November
2026 plans were absent in LAB. This does not establish live readiness; read the
actual deployed site's records using the steps above. No live checks are performed
or implied by this document.
