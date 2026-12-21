"""Assign current Engineering Legals responsibility without rewriting document history."""

import json
from collections import defaultdict
from datetime import datetime, time, timedelta

from frappe.utils import getdate, now_datetime

from engineering.controllers import asset_site_history
from engineering.controllers import engineering_legals_rules as rules

EXCLUDED_SITES = ("Duplicate Assets",)
# Use recent operational evidence to bridge late captures; submitted movements are
# read for the entire history by get_timelines, not just this window.
EVIDENCE_DAYS = 31
TRANSFER_REVIEW = "Transfer review"


def load_histories(asset_rows, as_at):
    return asset_site_history.get_timelines(
        asset_rows, as_at - timedelta(days=EVIDENCE_DAYS), as_at,
        recorded_movement_targets=True,
    )


def responsible_site(history, when):
    """A worked shift can establish the move early, without reverting between shifts."""
    if not history:
        return ""
    timeline = history["timeline"]
    movement_time, movement_site = next(
        (event for event in reversed(timeline) if event[0] is None or event[0] <= when),
        (None, ""),
    )
    evidence = [
        (start, priority, site)
        for priority, windows in ((0, history["breakdowns"]), (2, history["worked"]))
        for start, end, site in windows
        if site and start <= when and (priority == 2 or when < end)
    ]
    if movement_time:
        evidence.append((movement_time, 1, movement_site))
    if not evidence:
        return movement_site or ""
    effective, priority, site = max(evidence)
    sites = {s for t, p, s in evidence if t == effective and p == priority}
    return site if len(sites) == 1 else ""


def at_end_of_day(day):
    return datetime.combine(day, time.max)


def current_documents(docs, histories, as_at, *, transfer_allowed, now=None):
    """Return one latest document per machine/section, with only one active owner."""
    as_at = getdate(as_at)
    when = min(at_end_of_day(as_at), now) if now else at_end_of_day(as_at)
    owners = {name: responsible_site(history, when) for name, history in histories.items()}
    grouped = defaultdict(list)
    for doc in docs:
        fleet = doc.get("fleet_number")
        section = doc.get("sections")
        started = doc.get("start_date") or doc.get("creation")
        if fleet in owners and section and (not started or getdate(started) <= as_at):
            grouped[fleet, section].append(doc)

    def ordering(row):
        return (
            str(row.get("start_date") or row.get("creation") or "")[:10],
            str(row.get("modified") or ""),
            str(row.get("name") or ""),
        )

    result = []
    for (fleet, _section), group in grouped.items():
        site = owners[fleet]
        if not site or site in EXCLUDED_SITES:
            continue
        newest, *previous = sorted(group, key=ordering, reverse=True)
        origin = newest.get("site")
        expiry = newest.get("expiry_date")
        carried_from = ""
        review = False
        if expiry:
            # An expiry date is valid through the end of that day. An already
            # expired document never becomes a current overdue item at a later site.
            expiry_owner = (
                responsible_site(histories[fleet], at_end_of_day(getdate(expiry)))
                if getdate(expiry) < as_at else site
            )
            review = not origin or expiry_owner != site
            if not review and origin != site:
                review = not transfer_allowed(newest, site, as_at)
                if not review:
                    carried_from = origin
        elif origin != site:
            # A record with no expiry is evidence at its capture site only.
            continue

        result.append(dict(newest, responsible_site=site, carried_from=carried_from,
                           transfer_review=review,
                           previous_document=next((d for d in previous if d.get("site") == origin), None)))
    return result


def carryover_policy():
    """Legacy machine documents can travel; site-specific or uncertain rules need review."""
    configurations = {}

    def allowed(row, site, day):
        snapshot = row.get("expiry_rule_snapshot")
        if snapshot:
            try:
                policy = json.loads(snapshot) if isinstance(snapshot, str) else snapshot
                if not isinstance(policy, dict) or policy.get("source") != "Legacy":
                    return False
            except (TypeError, ValueError):
                return False
        if site not in configurations:
            try:
                configurations[site] = rules.load_configuration(site)
            except rules.frappe.ValidationError:
                configurations[site] = False
        configuration = configurations[site]
        if configuration is False:
            return False
        if configuration and configuration.enabled and (
            not configuration.effective_from or getdate(configuration.effective_from) <= day
        ):
            return False
        # These are machine-bound legacy rules. Site-wide certificates cannot carry over.
        variants = [
            rule for rule in rules.LEGACY_RULES if rule["section"] == row["sections"]
            and all(not rule[field] or rule[field] == row.get(field)
                    for field in ("vehicle_type", "lifting_type"))
        ]
        return len(variants) == 1 and bool(variants[0]["fleet_required"])

    return allowed


def report_documents(docs, asset_rows, as_at):
    return current_documents(
        docs, load_histories(asset_rows, as_at),
        as_at, transfer_allowed=carryover_policy(), now=now_datetime(),
    )


def status_label(row, base):
    if row["transfer_review"]:
        return TRANSFER_REVIEW
    if row["carried_from"]:
        carried = f"Carried over from {row['carried_from']}"
        return f"{base} | {carried}" if base and base != "-" else carried
    return base
