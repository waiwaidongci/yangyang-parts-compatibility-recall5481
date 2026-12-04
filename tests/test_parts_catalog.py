from service.domain import catalog
from tests.parts_setup import PartsCase


class CatalogTests(PartsCase):
    def test_alias_matches_case_spacing_and_fullwidth(self):
        self.add_model(aliases=["Office Jet 100"])
        result = catalog.resolve_model(self.db, "ＯＦＦＩＣＥ―ＪＥＴ１００")
        self.assertEqual(result["model_code"], "NX-100")
        self.assertEqual(result["matched_alias"], "Office Jet 100")

    def test_alias_collision_has_no_partial_model_registration(self):
        self.add_model(aliases=["Office Jet 100"])
        with self.assertRaisesRegex(ValueError, "lookup already used"):
            self.add_model("NX-200", aliases=["office-JET100"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            catalog.resolve_model(self.db, "NX-200")

    def test_canonical_alias_is_reserved(self):
        self.add_model()
        with self.assertRaises(ValueError):
            self.add_model("NX-200", aliases=["nx 100"])

    def test_alias_with_no_alphanumeric_characters_is_invalid(self):
        with self.assertRaisesRegex(ValueError, "letters or numbers"):
            self.add_model(aliases=["---"])

    def test_lifecycle_revisions_are_checked(self):
        self.add_part()
        newer = catalog.set_status(self.db, "ROLLER-A", 1, "hold")
        self.assertEqual(newer["status"], "hold")
        self.assertEqual(newer["lifecycle_revision"], 2)
        with self.assertRaisesRegex(ValueError, "stale"):
            catalog.set_status(self.db, "ROLLER-A", 1, "available")

    def test_category_and_interface_filter_parts(self):
        self.add_part()
        self.add_part("ROLLER-B", interface="FEED-20")
        self.add_part("TRAY-A", category="tray")
        selected = catalog.matching_parts(self.db, "roller", "FEED-14")
        self.assertEqual([part["part_code"] for part in selected], ["ROLLER-A"])

    def test_invalid_type_in_numeric_property_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "integer"):
            self.add_model(generation=True)
