"""Checks the Engineering and Fleet Management workspaces stay consistent.

Run with: python -m unittest tests.test_workspace_links
"""

import json
import unittest
from pathlib import Path

WORKSPACE_DIR = Path(__file__).resolve().parents[1] / "engineering" / "engineering" / "workspace"
WORKSPACES = ["engineering", "fleet_management"]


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


if __name__ == "__main__":
	unittest.main()
