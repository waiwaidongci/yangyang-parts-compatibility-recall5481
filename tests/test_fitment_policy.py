from service.domain import policy
from tests.parts_setup import PartsCase


class PolicyTests(PartsCase):
    def setUp(self):
        super().setUp()
        self.printer = self.add_model()
        self.part = self.add_part()

    def test_model_bench_evidence_can_confirm_replacement(self):
        tested = self.add_evidence(source="bench")
        result = policy.assess(self.printer, self.part, [tested])
        self.assertEqual(result["confidence"], "model_confirmed")
        self.assertEqual(result["evidence_score"], 9)

    def test_field_support_alone_does_not_confirm_replacement(self):
        tested = self.add_evidence(source="field")
        result = policy.assess(self.printer, self.part, [tested])
        self.assertEqual(result["decision"], "needs_review")
        self.assertEqual(result["reasons"], ["evidence_too_weak"])

    def test_manufacturer_series_support_can_confirm_replacement(self):
        tested = self.add_evidence(scope="series", target="NX")
        result = policy.assess(self.printer, self.part, [tested])
        self.assertEqual(result["confidence"], "series_confirmed")

    def test_documented_exclusion_prevents_recall_despite_support(self):
        tested = self.add_evidence()
        block = self.add_evidence("N-2", source="bench", outcome="blocks")
        result = policy.assess(self.printer, self.part, [tested, block])
        self.assertEqual(result["decision"], "blocked")
        self.assertEqual(result["reasons"], ["documented_exclusion"])
        self.assertEqual(result["exclusions"][0]["note_id"], "N-2")

    def test_low_authority_block_opens_review(self):
        tested = self.add_evidence()
        block = self.add_evidence("N-2", source="field", outcome="blocks")
        result = policy.assess(self.printer, self.part, [tested, block])
        self.assertEqual(result["decision"], "needs_review")
        self.assertEqual(result["reasons"], ["unresolved_field_report"])

    def test_repeated_source_reference_does_not_inflate_score(self):
        first = self.add_evidence()
        duplicate = self.add_evidence("N-2")
        report = policy.explanation(self.printer, self.part, [first, duplicate])
        self.assertEqual(len(report["supports"]), 1)
        self.assertEqual(report["source_breakdown"][0]["supports"], 1)
        self.assertEqual(report["evidence_score"], 12)

    def test_hard_constraints_remain_visible_alongside_documented_notes(self):
        wrong = self.add_part("TRAY-X", category="tray", interface="MOUNT-X", region="NA", status="hold")
        notes = [self.add_evidence(part_code="TRAY-X")]
        fit = policy.explanation(self.printer, wrong, notes, self.part)
        self.assertEqual(set(fit["reasons"]), {"region_mismatch", "category_mismatch", "interface_mismatch", "inventory_hold"})
        self.assertFalse(fit["mechanical_checks"]["available"])
        self.assertEqual(len(fit["supports"]), 1)
