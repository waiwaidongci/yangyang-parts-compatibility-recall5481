from service.domain import substitution
from tests.parts_setup import PartsCase


class SubstitutionTests(PartsCase):
    def setUp(self):
        super().setUp()
        for code in ("ROLLER-OLD", "ROLLER-A", "ROLLER-B", "ROLLER-C"):
            self.add_part(code)

    def test_walk_selects_shorter_path_and_orders_ties(self):
        self.add_route("RT-C", successor="ROLLER-C")
        self.add_route("RT-A", successor="ROLLER-A")
        self.add_route("RT-AB", "ROLLER-A", "ROLLER-B")
        self.add_route("RT-CB", "ROLLER-C", "ROLLER-B")
        paths = substitution.trace(self.db, "ROLLER-OLD", 2)
        self.assertEqual([row["part_code"] for row in paths["alternatives"]], ["ROLLER-A", "ROLLER-C", "ROLLER-B"])
        self.assertEqual(paths["alternatives"][2]["route_ids"], ["RT-A", "RT-AB"])

    def test_cycles_are_rejected_when_adding_a_route(self):
        self.add_route("RT-A")
        self.add_route("RT-B", "ROLLER-A", "ROLLER-B")
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.add_route("RT-X", "ROLLER-B", "ROLLER-OLD")

    def test_reactivation_cannot_create_cycle(self):
        self.add_route("RT-A")
        substitution.set_active(self.db, "RT-A", False, 1)
        self.add_route("RT-X", "ROLLER-A", "ROLLER-OLD")
        with self.assertRaisesRegex(ValueError, "cycle"):
            substitution.set_active(self.db, "RT-A", True, 2)

    def test_inbound_route_discovery_respects_visibility(self):
        self.add_route("RT-A")
        substitution.set_active(self.db, "RT-A", False, 1)
        self.assertEqual(substitution.inbound(self.db, "ROLLER-A")["routes"], [])
        historical = substitution.inbound(self.db, "ROLLER-A", True)
        self.assertEqual(historical["routes"][0]["route_revision"], 2)

    def test_mechanical_interface_mismatch_blocks_route(self):
        self.add_part("ROLLER-WIDE", interface="FEED-20")
        with self.assertRaisesRegex(ValueError, "physical interface"):
            self.add_route("RT-X", successor="ROLLER-WIDE")

    def test_terminal_listing_reports_depth_limited_routes(self):
        self.add_route("RT-A")
        self.add_route("RT-B", "ROLLER-A", "ROLLER-B")
        result = substitution.terminal_routes(self.db, "ROLLER-OLD", 1)
        self.assertEqual(result["terminal_routes"], [])
        self.assertEqual(result["depth_limited_routes"][0]["part_code"], "ROLLER-A")
        result = substitution.terminal_routes(self.db, "ROLLER-OLD", 2)
        self.assertEqual(result["terminal_routes"][0]["part_code"], "ROLLER-B")
