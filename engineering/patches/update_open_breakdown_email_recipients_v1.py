import frappe


ADD_BY_LOCATION = {
    "Gwab": [
        "arno@isambane.co.za",
        "grant.cummings@isambane.co.za",
        "richard@isambane.co.za",
        "vusi@isambane.co.za",
    ],
    "Klipfontein": [
        "arno@isambane.co.za",
        "grant.cummings@isambane.co.za",
        "vusi@isambane.co.za",
    ],
}

REMOVE_BY_LOCATION = {
    "Gwab": [
        "mandla@isambane.co.za",
    ],
}


def _norm(value):
    return str(value or "").strip().lower()


def _ensure_user(email):
    if frappe.db.exists("User", email):
        return

    first_name = (
        email.split("@", 1)[0]
        .replace(".", " ")
        .replace("_", " ")
        .replace("-", " ")
        .title()
    )

    user = frappe.new_doc("User")
    user.email = email
    user.first_name = first_name
    user.enabled = 1
    user.user_type = "Website User"
    user.send_welcome_email = 0
    user.flags.no_welcome_mail = True
    user.insert(ignore_permissions=True)


def execute():
    if not frappe.db.exists("DocType", "Plant Breakdown Settings"):
        return

    settings = frappe.get_single("Plant Breakdown Settings")

    available_locations = {
        row.name
        for row in frappe.get_all("Location", fields=["name"])
    }

    # Only apply mappings for locations configured on this site.
    active_add = {
        location: emails
        for location, emails in ADD_BY_LOCATION.items()
        if location in available_locations
    }

    active_remove = {
        location: emails
        for location, emails in REMOVE_BY_LOCATION.items()
        if location in available_locations
    }

    skipped = set(ADD_BY_LOCATION) - set(active_add)

    for location in sorted(skipped):
        print(f"SKIPPED recipient configuration: {location} does not exist.")

    changed = False

    all_emails = {
        email
        for emails in active_add.values()
        for email in emails
    }

    for email in sorted(all_emails):
        _ensure_user(email)

    for location, emails in active_remove.items():
        remove_set = {_norm(email) for email in emails}

        for row in list(settings.get("recipients_per_site") or []):
            if (
                _norm(row.location) == _norm(location)
                and _norm(row.user) in remove_set
            ):
                settings.remove(row)
                changed = True

    for location, emails in active_add.items():
        for email in emails:
            exists = any(
                _norm(row.location) == _norm(location)
                and _norm(row.user) == _norm(email)
                for row in settings.get("recipients_per_site") or []
            )

            if not exists:
                settings.append(
                    "recipients_per_site",
                    {"location": location, "user": email},
                )
                changed = True

    if changed:
        settings.save(ignore_permissions=True)
