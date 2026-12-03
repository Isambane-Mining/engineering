import frappe


def execute():
    if not frappe.db.exists(
        "DocType", "Machine Reliability Settings"
    ):
        return

    settings = frappe.get_single(
        "Machine Reliability Settings"
    )

    if not settings.categories:
        master = "Breakdown Failure Classification"

        if frappe.db.exists("DocType", master):
            available = frappe.get_all(
                master,
                pluck="name",
                limit_page_length=0,
            )

            if not available:
                print(
                    "SKIPPED Machine Reliability category seeding: "
                    "no failure classifications configured."
                )
            else:
                print(
                    "SKIPPED default category seeding: "
                    "no approved DEFAULT_CATEGORIES configuration."
                )

    ensure_navigation()

    if frappe.db.exists(
        "DocType", "Plant Breakdown or Maintenance"
    ):
        frappe.db.add_index(
            "Plant Breakdown or Maintenance",
            ["breakdown_start_datetime", "location"],
            "machine_reliability_date_site",
        )

    if frappe.db.exists("DocType", "Engineering Legals"):
        frappe.db.add_index(
            "Engineering Legals",
            ["start_date", "site"],
            "machine_reliability_date_site",
        )


def ensure_navigation():
    if not frappe.db.exists("Workspace", "Engineering"):
        return

    workspace = frappe.get_doc("Workspace", "Engineering")

    if any(
        x.link_to == "machine-reliability"
        for x in workspace.links
    ):
        return

    card_index = next(
        (
            i for i, x in enumerate(workspace.links)
            if x.type == "Card Break"
            and x.label == "Machine Information Report"
        ),
        None,
    )

    if card_index is None:
        return

    end = next(
        (
            i for i in range(card_index + 1, len(workspace.links))
            if workspace.links[i].type == "Card Break"
        ),
        len(workspace.links),
    )

    new_link = workspace.append(
        "links",
        {
            "type": "Link",
            "label": "Machine Reliability",
            "link_type": "Page",
            "link_to": "machine-reliability",
        },
    )

    workspace.links.remove(new_link)
    workspace.links.insert(end, new_link)
    workspace.links[card_index].link_count = end - card_index
    workspace.flags.ignore_links = True
    workspace.save(ignore_permissions=True)
