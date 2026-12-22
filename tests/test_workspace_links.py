"""Checks the Engineering and Fleet Management workspaces stay consistent.

Run with: python -m unittest tests.test_workspace_links
"""

import html
import json
import re
import unittest
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parents[1] / "engineering" / "engineering"
WORKSPACE_DIR = MODULE_DIR / "workspace"
WORKSPACES = ["engineering", "fleet_management"]
# v16 imports the module sidebar from here; the app-level workspace_sidebar/ folder is ignored
SIDEBAR_FILE = MODULE_DIR / "sidebar" / "engineering" / "engineering.json"


def load(name):
	return json.loads((WORKSPACE_DIR / name / f"{name}.json").read_text())


def cards(doc):
	"""Return {card label: (link_count, [link labels])} in file order."""
	out = {}
	current = None
	for entry in doc["links"]:
		if entry["type"] == "Card Break":
			current = entry["label"]
			out[current] = (entry["link_count"], [])
		else:
			out[current][1].append(entry["label"])
	return out


def card_entries(doc):
	"""Return {card label: [link entries]} in file order."""
	out = {}
	current = None
	for entry in doc["links"]:
		if entry["type"] == "Card Break":
			current = entry["label"]
			out[current] = []
		else:
			out[current].append(entry)
	return out


def sections(doc, size="h2"):
	"""Return {title: [blocks under it]} in page order: h2 for the sections, h4 for the topics in them."""
	out = {}
	for block in json.loads(doc["content"]):
		text = block["data"].get("text", "")
		if block["type"] == "header" and f'class="{size}"' in text:
			out[html.unescape(re.sub(r"<[^>]+>", "", text))] = []
		elif block["type"] == "header" and 'class="h2"' in text:
			out[None] = []
		elif out:
			out[list(out)[-1]].append(block)
	out.pop(None, None)
	return out


class TestWorkspaceLinks(unittest.TestCase):
	def test_card_link_count_matches_links(self):
		# a link_count lower than the links in the card hides the last links
		for name in WORKSPACES:
			for label, (count, links) in cards(load(name)).items():
				with self.subTest(workspace=name, card=label):
					self.assertEqual(count, len(links))

	def test_every_card_is_on_the_page(self):
		for name in WORKSPACES:
			doc = load(name)
			placed = {b["data"]["card_name"] for b in json.loads(doc["content"]) if b["type"] == "card"}
			with self.subTest(workspace=name):
				self.assertEqual(placed, set(cards(doc)))

	def test_engineering_cards_three_to_a_row(self):
		# col 4 everywhere; a full-width spacer after every third card
		run = 0
		for block in json.loads(load("engineering")["content"]):
			if block["type"] in ("card", "shortcut"):
				self.assertEqual(block["data"]["col"], 4)
			run = 0 if block["type"] in ("spacer", "header") else run + (block["type"] == "card")
			self.assertLessEqual(run, 3)

	def test_engineering_sections(self):
		# as the Production workspace: capture, then dashboards and reports by topic, then settings
		doc = load("engineering")
		self.assertEqual(list(sections(doc)), ["Capture", "Reports & Dashboards", "Settings & Retired"])
		self.assertEqual(
			list(sections(doc, "h4")),
			[
				"Availability and Downtime",
				"Machines and Condition",
				"Fleet and Legals",
				"Site and Productivity",
				"Diesel",
			],
		)
		for name in ("Capture", "Settings & Retired"):
			with self.subTest(section=name):
				self.assertEqual({b["type"] for b in sections(doc)[name]} - {"spacer", "paragraph"}, {"card"})

	def test_engineering_tiles_come_before_the_cards_of_their_topic(self):
		for name, blocks in sections(load("engineering"), "h4").items():
			kinds = [b["type"] for b in blocks if b["type"] in ("shortcut", "card")]
			with self.subTest(topic=name):
				self.assertEqual(kinds, sorted(kinds, key=lambda kind: kind == "card"))

	def test_weekly_performance_tool_tile_last_in_its_topic(self):
		blocks = sections(load("engineering"), "h4")["Site and Productivity"]
		tiles = [b["data"]["shortcut_name"] for b in blocks if b["type"] == "shortcut"]
		self.assertEqual(tiles[-1], "Weekly Performance Tool")

	def test_engineering_section_links(self):
		# Capture opens doctypes; a target is linked only once on the page
		doc = load("engineering")
		links = card_entries(doc)
		for block in sections(doc)["Capture"]:
			if block["type"] != "card":
				continue
			for entry in links[block["data"]["card_name"]]:
				with self.subTest(link=entry["label"]):
					self.assertEqual(entry["link_type"], "DocType")
		targets = [e["link_to"] for entries in links.values() for e in entries]
		targets += [s["link_to"] for s in doc["shortcuts"]]
		self.assertEqual(len(targets), len(set(targets)))

	def test_report_cards_hold_no_pages(self):
		# pages are dashboard tiles; the report cards hold forms and reports
		doc = load("engineering")
		links = card_entries(doc)
		for block in sections(doc)["Reports & Dashboards"]:
			for entry in links.get(block["data"].get("card_name"), []):
				with self.subTest(link=entry["label"]):
					self.assertNotEqual(entry["link_type"], "Page")

	def test_no_report_link_next_to_a_dashboard_showing_that_report(self):
		doc = load("engineering")
		shown = set()
		for shortcut in doc["shortcuts"]:
			if shortcut["type"] == "Page":
				for f in (MODULE_DIR / "page" / shortcut["link_to"].replace("-", "_")).glob("*.js"):
					shown |= set(re.findall(r'(?:REPORT_NAME = |report_name: )"([^"]+)"', f.read_text()))
		reports = {e["link_to"] for e in doc["links"] if e["type"] == "Link" and e["link_type"] == "Report"}
		self.assertTrue(shown)
		self.assertEqual(reports & shown, set())

	def test_availability_and_utilisation_set(self):
		# the Production and Engineering workspaces both carry this set; change it in both apps
		doc = load("engineering")
		targets = {e.get("link_to") for e in doc["links"]} | {s["link_to"] for s in doc["shortcuts"]}
		wanted = {
			"daily-availability-and-utilization-dashboard",
			"weekly-availability-",
			"Availability and Utilisation Month End Report",
			"Availability and Utilisation Engine",
			"Availability and Utilisation Engine (24)",
			"Availability and utilization Asset timeline",
			"Availability & Utilisation- Monthly",
			"Total Worked Hours vs Production Hours",
			"Avail and Util summary",
		}
		self.assertEqual(wanted - targets, set())

	def test_fleet_card_links_longest_label_first(self):
		# Engineering's card links are ordered by use instead
		for label, (_count, links) in cards(load("fleet_management")).items():
			lengths = [len(link) for link in links]
			with self.subTest(card=label):
				self.assertEqual(lengths, sorted(lengths, reverse=True))

	def test_engineering_shortcuts_same_width(self):
		content = json.loads(load("engineering")["content"])
		widths = {b["data"]["col"] for b in content if b["type"] == "shortcut"}
		self.assertEqual(widths, {4})

	def test_engineering_cards_at_most_six_links(self):
		for label, (count, _links) in cards(load("engineering")).items():
			with self.subTest(card=label):
				self.assertLessEqual(count, 6)

	def test_every_shortcut_block_has_a_shortcut(self):
		for name in WORKSPACES:
			doc = load(name)
			shortcuts = {s["label"] for s in doc["shortcuts"]}
			blocks = {
				b["data"]["shortcut_name"] for b in json.loads(doc["content"]) if b["type"] == "shortcut"
			}
			with self.subTest(workspace=name):
				self.assertEqual(blocks - shortcuts, set())

	def test_capture_points_are_labelled(self):
		capture = {
			"Mechanical Service Report",
			"Component Replacement Report",
			"Mechanical Daily Worksheet",
			"Engineering Checklist Register",
			"Engineering LDV Checklist Register",
			"Pre Use Deviation",
			"Plant Breakdown or Maintenance",
			"Isambane sample input",
			"OEM Booking",
			"Service Schedule",
			"Fleet Planning",
			"Vehicle Allocation",
			"Vehicle Licence",
			"Fleet Card Transaction",
			"Repair Log Sheet",
			"Support Equipment",
			"Machine File",
			"Machine Condition Assessment",
			"Mechanical Downtime sign-off",
			"Travel Log Sheet",
			"Tyre Master",
			"Tyre Survey",
		}
		for name in WORKSPACES:
			for entry in load(name)["links"]:
				if (
					entry["type"] == "Link"
					and entry["link_type"] == "DocType"
					and entry["link_to"] in capture
				):
					with self.subTest(workspace=name, link=entry["label"]):
						self.assertTrue(entry["label"].endswith(" (Capture)"))


class TestSidebar(unittest.TestCase):
	def setUp(self):
		self.items = json.loads(SIDEBAR_FILE.read_text())["items"]

	def test_page_items_point_at_app_pages(self):
		pages = {
			json.loads(p.read_text())["name"]
			for p in (MODULE_DIR / "page").glob("*/*.json")
			if p.parent.name == p.stem
		}
		for item in self.items:
			if item["link_type"] == "Page":
				with self.subTest(item=item["label"]):
					self.assertIn(item["link_to"], pages)

	def test_most_used_links_are_on_the_workspace(self):
		# the sidebar's Most Used section repeats the busiest workspace links
		start = next(i for i, item in enumerate(self.items) if item["label"] == "Most Used")
		self.assertEqual(self.items[start]["type"], "Section Break")
		children = [item for item in self.items[start + 1 :] if item["child"]]
		self.assertTrue(children)
		workspace = {
			(e["link_type"], e["link_to"]) for e in load("engineering")["links"] if e["type"] == "Link"
		}
		for item in children:
			with self.subTest(item=item["label"]):
				self.assertIn((item["link_type"], item["link_to"]), workspace)


if __name__ == "__main__":
	unittest.main()
