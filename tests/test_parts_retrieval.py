from service.domain import catalog, retrieval
from tests.parts_setup import PartsCase


class RetrievalTests(PartsCase):
    def setUp(self):
        super().setUp()
        self.add_model(aliases=["Office NX"])
        self.add_model("NX-200", generation=3)
        self.add_part("ROLLER-OLD", status="retired")
        self.add_part()
        self.add_part("ROLLER-B")
        self.add_part("ROLLER-C", region="NA")
        self.add_evidence()
        self.add_evidence("N-2", part_code="ROLLER-B", scope="series", target="NX", maximum_generation=2)
        self.add_evidence("N-3", part_code="ROLLER-C")
        self.add_route("RT-A")
        self.add_route("RT-B", "ROLLER-A", "ROLLER-B")
        self.request = {"printer": "office nx", "installed_part": "ROLLER-OLD"}

    def test_recall_returns_ranked_candidates_and_document_path(self):
        result = retrieval.recall(self.db, self.request)
        self.assertEqual(result["candidate_codes"], ["ROLLER-A", "ROLLER-B"])
        self.assertEqual(result["candidates"][1]["route"]["route_ids"], ["RT-A", "RT-B"])
        self.assertEqual(result["counts"], {"compatible": 2, "blocked": 1, "needs_review": 0})

    def test_compatible_sku_outside_hop_budget_remains_available_in_general_search(self):
        self.assertEqual(retrieval.recall(self.db, {**self.request, "max_hops": 1})["candidate_count"], 2)
        restricted = retrieval.recall(self.db, {**self.request, "max_hops": 1, "route_only": True})
        self.assertEqual(restricted["candidate_codes"], ["ROLLER-A"])

    def test_path_alone_does_not_make_candidate_fit(self):
        self.add_part("ROLLER-NOEVID")
        self.add_route("RT-X", successor="ROLLER-NOEVID")
        restricted = retrieval.recall(self.db, {**self.request, "route_only": True})
        self.assertEqual(restricted["candidate_codes"], ["ROLLER-A", "ROLLER-B"])
        self.assertEqual(restricted["counts"]["needs_review"], 1)

    def test_minimum_confidence_and_region_exclusion_can_be_explained(self):
        query = {**self.request, "minimum_confidence": "model_confirmed"}
        result = retrieval.recall(self.db, query)
        self.assertEqual(result["candidate_codes"], ["ROLLER-A"])
        exclusions = retrieval.diagnose(self.db, query)
        self.assertEqual(exclusions["reason_counts"], {"below_required_confidence": 1, "region_mismatch": 1})

    def test_changed_catalog_lifecycle_affects_search_immediately(self):
        catalog.set_status(self.db, "ROLLER-A", 1, "hold")
        fit = retrieval.recall(self.db, self.request)
        self.assertEqual(fit["candidate_codes"], ["ROLLER-B"])

    def test_compare_surfaces_model_generation_difference(self):
        result = retrieval.compare_models(self.db, {"printers": ["nx100", "nx200"], "part_code": "ROLLER-B"})
        self.assertEqual(result["compatible_models"], ["NX-100"])
        self.assertEqual(result["comparison"][1]["reasons"], ["no_applicable_evidence"])

    def test_comparison_rejects_the_same_model_through_two_aliases(self):
        query = {"printers": ["Office NX", "NX-100"], "part_code": "ROLLER-B"}
        with self.assertRaisesRegex(ValueError, "repeat one printer"):
            retrieval.compare_models(self.db, query)

    def test_part_category_and_route_only_require_supported_inputs(self):
        with self.assertRaisesRegex(ValueError, "disagrees"):
            retrieval.recall(self.db, {**self.request, "category": "tray"})
        with self.assertRaisesRegex(ValueError, "installed part"):
            retrieval.recall(self.db, {"printer": "NX-100", "category": "roller", "route_only": True})

    def test_interface_groups_include_only_compatible_catalog_parts(self):
        self.add_part("ROLLER-WIDE", interface="FEED-20")
        self.add_evidence("N-W", part_code="ROLLER-WIDE")
        query = {"printer": "NX-100", "category": "roller"}
        result = retrieval.required_interfaces(self.db, query)
        self.assertEqual(result["interfaces"], [
            {"interface": "FEED-14", "compatible_parts": ["ROLLER-A", "ROLLER-B"]},
            {"interface": "FEED-20", "compatible_parts": ["ROLLER-WIDE"]},
        ])
