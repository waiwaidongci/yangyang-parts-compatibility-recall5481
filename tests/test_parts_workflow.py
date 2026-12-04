import tempfile
from pathlib import Path
from unittest import TestCase

from service.application import Application
from service.domain import workflow
from service.errors import ServiceError
from service.scenario import load_steps, play
from tests.parts_setup import model, part


class WorkflowTests(TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db_path = Path(temporary.name) / "parts.db"
        self.app = Application(self.db_path, workflow.configure, workflow.ACTIONS)

    def test_filesystem_demo_has_updated_recall(self):
        result = play(self.app, load_steps(Path(__file__).parents[1] / "fixtures/demo.json"))
        recalls = [step["result"]["candidate_codes"] for step in result["steps"] if step["action"] == "recall_parts"]
        self.assertIn(["ROLLER-A", "ROLLER-B"], recalls)
        self.assertIn(["ROLLER-B"], recalls)

    def test_restarted_application_can_read_registered_model_alias(self):
        self.app.dispatch("register_printer", model(aliases=["Compact NX"]))
        restarted = Application(self.db_path, workflow.configure, workflow.ACTIONS)
        data, _ = restarted.dispatch("resolve_printer", {"printer": "Compact NX"})
        self.assertEqual(data["model_code"], "NX-100")

    def test_invalid_write_does_not_persist_shadow_fields(self):
        with self.assertRaises(ServiceError) as raised:
            self.app.dispatch("register_part", part(mechanical_signature="unvalidated"))
        self.assertEqual(raised.exception.status, 422)
        with self.assertRaises(ServiceError):
            self.app.dispatch("part_details", {"part_code": "ROLLER-A"})
