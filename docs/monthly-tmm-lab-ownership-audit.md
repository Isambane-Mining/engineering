# LAB ownership audit — Water Bowsers and TLBs

Run on 1 December 2026 against `juan.isambane.co.za`; read-only source access.
All 29 distinct available historical non-cancelled MPP intervals were checked:
13 at GWAB and 16 at Klipfontein, with both ownership scopes (58 summaries).
No invalid/incomplete/future periods were skipped and no report source data was changed.

The audit directly reused Daily’s `fetch_grouped_data` and
`build_scope_averages_from_source_rows`, with exact MPP dates, Production Machines
and 100% A & U. These are current Engine calculations using current Asset and
planning metadata, not frozen historical snapshots or evidence of a completed
Pre-Use submission for every generated shift. No Daily UI audit is implied.

**Isambane & Excavo Assets:** neither Water Bowser nor TLB had a positive
value in any of the 29 intervals. Both categories returned N/A in all intervals.
**Suppliers Assets:** both categories were positive in all 13 GWAB intervals and
in 15 of the 16 Klipfontein intervals. Klipfontein 1–30 April 2025 returned N/A
for both ownerships and both categories. There was no GWAB April 2025 MPP.

Every positive result is listed below. Cells show **raw Engine % → Daily display %**;
ownership is **Suppliers Assets** for every listed row. Values above 100% remain
raw diagnostic values, with the displayed ownership percentage capped at 100%.

| Site | Exact MPP interval | Ownership | Water Bowser raw → display | TLB raw → display |
|---|---|---|---:|---:|
| Gwab | 2025-07-21–2025-08-17 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Gwab | 2025-08-18–2025-09-21 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Gwab | 2025-09-22–2025-10-19 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Gwab | 2025-10-20–2025-11-23 | Suppliers Assets | 103.981% → 100.0% | 100.000% → 100.0% |
| Gwab | 2025-11-24–2025-12-21 | Suppliers Assets | 103.704% → 100.0% | 100.000% → 100.0% |
| Gwab | 2025-12-22–2026-01-25 | Suppliers Assets | 107.222% → 100.0% | 100.000% → 100.0% |
| Gwab | 2026-01-26–2026-02-22 | Suppliers Assets | 102.778% → 100.0% | 100.000% → 100.0% |
| Gwab | 2026-02-23–2026-03-22 | Suppliers Assets | 105.556% → 100.0% | 100.000% → 100.0% |
| Gwab | 2026-03-23–2026-04-19 | Suppliers Assets | 111.806% → 100.0% | 100.000% → 100.0% |
| Gwab | 2026-04-20–2026-05-17 | Suppliers Assets | 108.102% → 100.0% | 100.000% → 100.0% |
| Gwab | 2026-05-18–2026-06-21 | Suppliers Assets | 110.211% → 100.0% | 101.321% → 100.0% |
| Gwab | 2026-06-22–2026-07-19 | Suppliers Assets | 143.590% → 100.0% | 136.752% → 100.0% |
| Gwab | 2026-07-20–2026-08-23 | Suppliers Assets | 80.000% → 80.0% | 100.175% → 100.0% |
| Klipfontein | 2025-06-01–2025-06-30 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-07-01–2025-07-31 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-07-21–2025-08-17 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-08-18–2025-09-21 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-09-22–2025-10-19 | Suppliers Assets | 100.000% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-10-20–2025-11-23 | Suppliers Assets | 100.602% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-11-24–2025-12-21 | Suppliers Assets | 101.389% → 100.0% | 100.000% → 100.0% |
| Klipfontein | 2025-12-22–2026-01-25 | Suppliers Assets | 103.254% → 100.0% | 104.752% → 100.0% |
| Klipfontein | 2026-01-26–2026-02-22 | Suppliers Assets | 103.472% → 100.0% | 108.565% → 100.0% |
| Klipfontein | 2026-02-23–2026-03-22 | Suppliers Assets | 103.588% → 100.0% | 107.870% → 100.0% |
| Klipfontein | 2026-03-23–2026-04-19 | Suppliers Assets | 108.738% → 100.0% | 106.944% → 100.0% |
| Klipfontein | 2026-04-20–2026-05-17 | Suppliers Assets | 108.050% → 100.0% | 106.713% → 100.0% |
| Klipfontein | 2026-05-18–2026-06-21 | Suppliers Assets | 113.889% → 100.0% | 98.182% → 98.2% |
| Klipfontein | 2026-06-22–2026-07-19 | Suppliers Assets | 94.816% → 94.8% | 82.091% → 82.1% |
| Klipfontein | 2026-07-20–2026-08-23 | Suppliers Assets | 104.678% → 100.0% | 97.769% → 97.8% |

The intervals are each plan’s exact dates, audited independently. In particular,
Klipfontein’s 1–31 July 2025 and 21 July–17 August 2025 plans overlap; these
results do not certify that Monthly’s MPP conflict checks would allow their export.
September–November 2026 MPP plans are absent in this LAB snapshot.

## Monthly All Assets calculation

This historical audit covered the two Production ownership summaries. Monthly's
current calculation also includes Isambane & Excavo Swing/Spare, matching the
three cards Daily displays for All Assets / Production + Swing/Spare Machines /
100% A & U. Cap each card at 100%, average strictly positive values equally, and
show N/A if none is positive. Supplier Swing/Spare is not displayed or included.
See [Monthly TMM documentation](monthly-tmm-assurance.md) for the current shared
ERP/PowerPoint result and raw card diagnostics. GWAB hides Drills and FELs.

## Klipfontein August 2026 — three-card verification

Verified against actual LAB source records for **20 July–23 August 2026**.
Daily’s actual renderer produced the Isambane & Excavo Production and
Swing/Spare bands plus the Supplier Production band. Each displayed availability
was checked against its underlying Engine summary. No Supplier Swing/Spare band
was rendered or included in Monthly.

Values below are underlying card percentages before one-decimal display
formatting. Daily displays missing values as 0.0%; raw missing values are listed
as N/A here to distinguish them from known zero. Monthly excludes both missing
and zero values. An above-100% raw card is capped before the mean.

| Category | In-house Production raw % | In-house Swing/Spare raw % | Supplier Production raw % | Monthly mean % |
|---|---:|---:|---:|---:|
| ADTs | 93.595 | 70.765 | 96.454 | 86.938 |
| Excavators | 99.612 | 0.000 | 98.930 | 99.271 |
| Drills | N/A | N/A | 99.987 | 99.987 |
| Graders | N/A | N/A | 89.140 | 89.140 |
| FELs | N/A | N/A | N/A | N/A |
| Dozers | 91.189 | N/A | N/A | 91.189 |
| Service trucks | 51.579 | N/A | N/A | 51.579 |
| TLBs | N/A | N/A | 97.769 | 97.769 |
| Water bowsers | N/A | N/A | 104.678 | 100.000 |
| Diesel bowsers | 100.000 | N/A | N/A | 100.000 |

ADTs: `(93.595 + 70.765 + 96.454) / 3 = 86.938%`.
Excavators: `(99.612 + 98.930) / 2 = 99.271%`; the known zero Swing/Spare card
is excluded. Water Bowsers: the Supplier raw 104.678% is capped to 100%.

The verifier used a SQL **READ ONLY** transaction. It captured only Error Log
calls with title **Missing Startup and Fatigue specification**, in script-local
memory, leaving Engine code and setup unchanged. Missing configurations were:

- `Klipfontein-Day-Sunday`
- `Klipfontein-Night-Sunday`

The existing Engine returns zero planned Startup/Fatigue hours when these
configurations are absent. The reported values therefore reflect current LAB
setup; the missing specification still requires an authorised configuration review.

Local `get_report`, ERP SVG generation, native PowerPoint charts and embedded
workbooks were checked against this shared result. After the approved LAB web
worker reload, the authenticated ERP graph matched all ten categories, including
ADTs at 86.938%. The fresh Download Presentation result,
`Monthly TMM Assurance Klipfontein 2026-08.pptx`, opened successfully and its native
chart caches and embedded workbooks matched the ERP values across all three
monthly series. The focused suite passed 12 checks, including positive, zero,
missing, above-100% and hidden Supplier Swing/Spare cases, GWAB visibility,
editable charts, descriptions, print permissions and save-before-download.
