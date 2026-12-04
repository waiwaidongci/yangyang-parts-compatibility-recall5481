from service.domain import records
from tests.parts_setup import PartsCase


class RecordsTests(PartsCase):
    def setUp(self):
        super().setUp()
        self.old = self.add_model(generation=1)
        self.modern = self.add_model("NX-200", generation=3)
        self.add_part()

    def test_series_bounds_apply_to_generation_inclusive(self):
        self.add_evidence(scope="series", target="NX", minimum_generation=1, maximum_generation=2)
        self.assertEqual(len(records.applicable(self.db, self.old)), 1)
        self.assertEqual(records.applicable(self.db, self.modern), [])

    def test_exact_scope_cannot_limit_generation(self):
        with self.assertRaisesRegex(ValueError, "apply to series"):
            self.add_evidence(minimum_generation=1)

    def test_latest_revision_controls_current_coverage(self):
        self.add_evidence()
        self.add_evidence(outcome="withdrawn", explanation="Bulletin superseded.", expected_revision=1)
        self.assertEqual(records.applicable(self.db, self.old), [])
        history = records.history(self.db, "N-1", limit=1)
        self.assertEqual(history["next_after_revision"], 1)
        rest = records.history(self.db, "N-1", after_revision=history["next_after_revision"])
        self.assertEqual(rest["revisions"][0]["outcome"], "withdrawn")

    def test_revisions_keep_evidence_identity(self):
        self.add_evidence()
        with self.assertRaisesRegex(ValueError, "different source or coverage"):
            self.add_evidence(source="bench", expected_revision=1, outcome="blocks")

    def test_evidence_requires_a_canonical_model_code(self):
        self.add_model("ZZ-10", aliases=["Marketing 10"])
        with self.assertRaisesRegex(ValueError, "canonical model code"):
            self.add_evidence(target="MARKETING-10")

    def test_coverage_counts_only_the_newest_revision(self):
        self.add_evidence()
        self.add_evidence(outcome="blocks", explanation="Unexpected clearance issue.", expected_revision=1)
        report = records.coverage(self.db, {"part_code": "ROLLER-A"})
        self.assertEqual(report["coverage"], [{"scope": "model", "outcome": "blocks", "count": 1}])

    def test_covered_models_are_ordered_by_generation(self):
        self.add_model("NX-150", generation=2)
        self.add_evidence(scope="series", target="NX", minimum_generation=2)
        self.assertEqual(records.affected_models(self.db, "N-1")["covered_models"], ["NX-150", "NX-200"])
