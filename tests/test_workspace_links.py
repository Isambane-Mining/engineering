"""Checks the Engineering and Fleet Management workspaces stay consistent.

Run with: python -m unittest tests.test_workspace_links
"""

import json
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


def engineering_sections(doc):
	"""Return {h3 heading text: [blocks under it]} for the page content, in order."""
	out = {}
	current = None
	for block in json.loads(doc["content"]):
		text = block["data"].get("text", "")
		if block["type"] == "header" and 'class="h3"' in text:
			current = text.split(">", 1)[1].split("<", 1)[0]
			out[current] = []
		elif current:
			out[current].append(block)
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

	def test_engineering_cards_shortest_first(self):
		# within each section cards sit three to a row, shortest at the top, so cards in a
		# row stay about the same length
		doc = load("engineering")
		sizes = {label: count for label, (count, _links) in cards(doc).items()}
		for section, blocks in engineering_sections(doc).items():
			card_blocks = [b["data"] for b in blocks if b["type"] == "card"]
			lengths = [sizes[b["card_name"]] for b in card_blocks]
			with self.subTest(section=section):
				self.assertEqual(lengths, sorted(lengths))
				self.assertTrue(all(b["col"] == 4 for b in card_blocks))

	def test_engineering_sections(self):
		# Dashboards holds only shortcuts; the other sections only cards
		sections = engineering_sections(load("engineering"))
		self.assertEqual(list(sections), ["Dashboards", "Capture", "Reports", "Settings", "Unfinished"])
		kinds = {name: {b["type"] for b in blocks} - {"spacer"} for name, blocks in sections.items()}
		self.assertEqual(kinds["Dashboards"], {"shortcut"})
		for name in ("Capture", "Reports", "Settings", "Unfinished"):
			with self.subTest(section=name):
				self.assertEqual(kinds[name], {"card"})

	def test_engineering_section_links(self):
		# Capture and Settings open doctypes; a target is linked only once on the page
		doc = load("engineering")
		links = {label: entries for label, entries in card_entries(doc).items()}
		for section, blocks in engineering_sections(doc).items():
			for block in blocks:
				if block["type"] != "card" or section not in ("Capture", "Settings"):
					continue
				for entry in links[block["data"]["card_name"]]:
					with self.subTest(section=section, link=entry["label"]):
						self.assertEqual(entry["link_type"], "DocType")
		targets = [e["link_to"] for entries in links.values() for e in entries]
		targets += [s["link_to"] for s in doc["shortcuts"]]
		self.assertEqual(len(targets), len(set(targets)))

	def test_card_links_longest_label_first(self):
		for name in WORKSPACES:
			for label, (_count, links) in cards(load(name)).items():
				lengths = [len(link) for link in links]
				with self.subTest(workspace=name, card=label):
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

	def test_dashboards_are_in_the_sidebar(self):
		targets = {item["link_to"] for item in self.items}
		for page in (
			"site-dashboard",
			"daily-availability-and-utilization-dashboard",
			"daily-availability-dashboard",
		):
			with self.subTest(page=page):
				self.assertIn(page, targets)


if __name__ == "__main__":
	unittest.main()
