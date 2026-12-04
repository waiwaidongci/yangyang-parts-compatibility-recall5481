import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import catalog, experiment, workflow
from service.errors import ServiceError
from tests.parts_setup import PartsCase


class ExperimentCase(PartsCase):
    def setUp(self):
        super().setUp()
        self.add_model(aliases=["Office NX"])
        self.add_part("ROLLER-OLD", status="retired")
        for code in ("ROLLER-A", "ROLLER-B", "ROLLER-C", "ROLLER-D"):
            self.add_part(code)
        self.add_route("RT-1", "ROLLER-OLD", "ROLLER-A")
        self.add_route("RT-2", "ROLLER-A", "ROLLER-B")
        self.add_evidence("N-A", part_code="ROLLER-A", scope="series", target="NX")
        self.add_evidence("N-B", part_code="ROLLER-B", source="bench")
        self.add_evidence("N-C", part_code="ROLLER-C")
        self.add_evidence("N-D", part_code="ROLLER-D", source="bench")
        self.request = {"printer": "office nx", "installed_part": "ROLLER-OLD"}

    def open(self, experiment_id="EXP-1", page_size=1, **patch):
        return experiment.create(self.db, {"experiment_id": experiment_id, "page_size": page_size,
                                           **self.request, **patch})

    def page(self, page_index, experiment_id="EXP-1"):
        return experiment.fetch_page(self.db, {"experiment_id": experiment_id, "page_index": page_index})

    def tally(self, experiment_id="EXP-1"):
        return experiment.results(self.db, {"experiment_id": experiment_id})


class ExperimentTests(ExperimentCase):
    def test_open_snapshots_one_recall_with_both_rankings(self):
        result = self.open(page_size=2)
        self.assertEqual(result["model_code"], "NX-100")
        self.assertEqual(result["pool_size"], 4)
        self.assertEqual(result["page_size"], 2)
        self.assertEqual(result["evidence_order"], ["ROLLER-C", "ROLLER-B", "ROLLER-D", "ROLLER-A"])
        self.assertEqual(result["distance_order"], ["ROLLER-A", "ROLLER-B", "ROLLER-C", "ROLLER-D"])

    def test_open_requires_an_installed_part_and_candidates(self):
        with self.assertRaisesRegex(ValueError, "installed part"):
            experiment.create(self.db, {"experiment_id": "EXP-2", "printer": "office nx"})
        self.add_part("TRAY-1", category="tray", interface="TRAY-IN")
        with self.assertRaisesRegex(ValueError, "at least one compatible"):
            self.open(installed_part="TRAY-1")

    def test_pairs_take_turns_and_show_each_part_once(self):
        self.open(page_size=2)
        pairs = self.page(0)["pairs"]
        self.assertEqual([pair["pair_index"] for pair in pairs], [0, 1])
        self.assertEqual([pair["first_pick"] for pair in pairs], ["evidence", "distance"])
        self.assertEqual(pairs[0]["slots"]["evidence"]["part_code"], "ROLLER-C")
        self.assertEqual(pairs[0]["slots"]["distance"]["part_code"], "ROLLER-A")
        self.assertEqual(pairs[1]["slots"]["distance"]["part_code"], "ROLLER-B")
        self.assertEqual(pairs[1]["slots"]["evidence"]["part_code"], "ROLLER-D")
        shown = [slot["part_code"] for pair in pairs for slot in pair["slots"].values()]
        self.assertEqual(len(shown), len(set(shown)))
        self.assertTrue(all(pair["complete"] for pair in pairs))

    def test_refetch_keeps_shown_positions_and_attribution(self):
        self.open(page_size=1)
        first = self.page(0)
        self.assertEqual(self.page(0)["pairs"], first["pairs"])
        catalog.set_status(self.db, "ROLLER-C", 1, "hold")
        still = self.page(0)
        self.assertEqual(still["pairs"][0]["slots"]["evidence"]["part_code"], "ROLLER-C")
        self.assertEqual(still["pairs"][0]["slots"]["evidence"]["impression_id"],
                         first["pairs"][0]["slots"]["evidence"]["impression_id"])

    def test_discontinued_candidate_is_backfilled_by_same_side(self):
        self.open(page_size=1)
        self.page(0)
        catalog.set_status(self.db, "ROLLER-B", 1, "hold")
        pair = self.page(1)["pairs"][0]
        self.assertEqual(pair["slots"]["distance"]["part_code"], "ROLLER-D")
        self.assertIsNone(pair["slots"]["evidence"])
        self.assertFalse(pair["complete"])
        catalog.set_status(self.db, "ROLLER-B", 2, "available")
        pair = self.page(1)["pairs"][0]
        self.assertEqual(pair["slots"]["evidence"]["part_code"], "ROLLER-B")
        self.assertEqual(pair["slots"]["distance"]["part_code"], "ROLLER-D")
        self.assertTrue(pair["complete"])

    def test_fetching_ahead_allocates_intermediate_pairs_once(self):
        self.open(page_size=1)
        page = self.page(2)
        self.assertEqual([pair["pair_index"] for pair in page["pairs"]], [2])
        self.assertEqual(page["pairs"][0]["slots"], {"evidence": None, "distance": None})
        self.assertFalse(page["has_more"])
        self.assertEqual([pair["pair_index"] for pair in self.tally()["pairs"]], [0, 1])

    def test_unknown_experiment_and_bad_page_index(self):
        with self.assertRaisesRegex(ValueError, "Unknown recall experiment"):
            self.page(0, "EXP-MISSING")
        self.open()
        with self.assertRaises(ValueError):
            self.page(-1)

    def test_confirmation_waits_for_the_other_side(self):
        self.open(page_size=1)
        self.page(0)
        catalog.set_status(self.db, "ROLLER-B", 1, "hold")
        self.page(1)
        answer = experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-D",
                                              "repair_ref": "WO-1"})
        self.assertEqual((answer["pair_index"], answer["side"]), (1, "distance"))
        self.assertFalse(answer["pair_complete"])
        self.assertFalse(answer["scored"])
        tally = self.tally()
        self.assertEqual(tally["sides"]["distance"]["pending_confirmations"], 1)
        self.assertEqual(tally["sides"]["distance"]["selected"], 0)
        self.assertEqual(tally["scores"], [])
        catalog.set_status(self.db, "ROLLER-B", 2, "available")
        self.page(1)
        tally = self.tally()
        self.assertEqual(tally["sides"]["distance"]["pending_confirmations"], 0)
        self.assertEqual(tally["sides"]["distance"]["selected"], 1)
        score, = tally["scores"]
        self.assertEqual((score["pair_index"], score["side"], score["part_code"]),
                         (1, "distance", "ROLLER-D"))
        self.assertEqual(score["impression_id"], answer["impression_id"])
        self.assertEqual(score["confirmation_ids"], [answer["confirmation_id"]])

    def test_confirmation_is_kept_when_part_is_discontinued_later(self):
        self.open(page_size=1)
        self.page(0)
        self.page(1)
        answer = experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-C",
                                              "repair_ref": "WO-1"})
        self.assertTrue(answer["scored"])
        catalog.set_status(self.db, "ROLLER-C", 1, "retired")
        again = experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-C",
                                             "repair_ref": "WO-2"})
        self.assertTrue(again["scored"])
        tally = self.tally()
        self.assertEqual(tally["sides"]["evidence"]["selected"], 1)
        score, = [entry for entry in tally["scores"] if entry["part_code"] == "ROLLER-C"]
        self.assertEqual(score["confirmation_ids"], [answer["confirmation_id"], again["confirmation_id"]])

    def test_confirmation_requires_a_shown_part(self):
        self.open(page_size=1)
        self.page(0)
        with self.assertRaisesRegex(ValueError, "not shown"):
            experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-D"})
        with self.assertRaises(ValueError):
            experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-ZZ"})

    def test_repair_ref_registers_once_per_experiment(self):
        self.open(page_size=1)
        self.page(0)
        experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-C",
                                     "repair_ref": "WO-1"})
        with self.assertRaises(sqlite3.IntegrityError):
            experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-A",
                                         "repair_ref": "WO-1"})

    def test_results_trace_every_score_to_its_impression(self):
        self.open(page_size=1)
        self.page(0)
        self.page(1)
        experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-C",
                                     "repair_ref": "WO-1"})
        experiment.confirm(self.db, {"experiment_id": "EXP-1", "part_code": "ROLLER-B",
                                     "repair_ref": "WO-2"})
        tally = self.tally()
        self.assertEqual(len(tally["scores"]), 2)
        slots = {}
        for pair in tally["pairs"]:
            for side, slot in pair["slots"].items():
                if slot:
                    slots[slot["impression_id"]] = (pair["pair_index"], side, slot["part_code"])
        for score in tally["scores"]:
            self.assertEqual(slots[score["impression_id"]],
                             (score["pair_index"], score["side"], score["part_code"]))
            self.assertTrue(score["shown_at"])
        self.assertEqual(tally["sides"]["evidence"]["selected"], 1)
        self.assertEqual(tally["sides"]["distance"]["selected"], 1)
        self.assertEqual(tally["sides"]["evidence"]["scored_pairs"], 2)


class ExperimentServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = Application(Path(self.directory.name) / "exp.sqlite3",
                               workflow.configure, workflow.ACTIONS, workflow.REPLAY_ACTIONS)
        self.call("register_printer", {"model_code": "NX-100", "series": "NX", "region": "EU",
                                       "generation": 2, "aliases": ["Office NX"]})
        self.call("register_part", {"part_code": "ROLLER-OLD", "category": "roller",
                                    "interface": "FEED-14", "status": "retired"})
        for code in ("ROLLER-A", "ROLLER-B", "ROLLER-C", "ROLLER-D"):
            self.call("register_part", {"part_code": code, "category": "roller", "interface": "FEED-14"})
        self.call("add_supersession", {"route_id": "RT-1", "prior_part": "ROLLER-OLD",
                                       "next_part": "ROLLER-A", "bulletin": "SPARE-RT-1"})
        self.call("add_supersession", {"route_id": "RT-2", "prior_part": "ROLLER-A",
                                       "next_part": "ROLLER-B", "bulletin": "SPARE-RT-2"})
        self.evidence("N-A", "ROLLER-A", "manufacturer", "series", "NX")
        self.evidence("N-B", "ROLLER-B", "bench")
        self.evidence("N-C", "ROLLER-C", "manufacturer")
        self.evidence("N-D", "ROLLER-D", "bench")
        self.open_data = {"experiment_id": "EXP-1", "printer": "Office NX",
                          "installed_part": "ROLLER-OLD", "page_size": 1}
        self.call("open_experiment", self.open_data, "open-1")

    def call(self, action, data, request_id=None):
        return self.app.dispatch(action, data, request_id)

    def evidence(self, note_id, part_code, source, scope="model", target="NX-100"):
        self.call("record_fitment", {"note_id": note_id, "part_code": part_code, "scope": scope,
                                     "target": target, "source": source, "reference": "SVC-NX-42",
                                     "outcome": "fits", "explanation": "Approved for this feed assembly.",
                                     "expected_revision": 0})

    def test_open_retry_replays_the_snapshot(self):
        result, replayed = self.call("open_experiment", self.open_data, "open-1")
        self.assertTrue(replayed)
        self.assertEqual(result["experiment_id"], "EXP-1")
        with self.assertRaises(ServiceError) as caught:
            self.call("open_experiment", {**self.open_data, "page_size": 2}, "open-1")
        self.assertEqual(caught.exception.status, 409)

    def test_concurrent_fetches_and_retries_share_positions(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda _: self.call("fetch_experiment_page",
                                    {"experiment_id": "EXP-1", "page_index": 0}, "page-0"),
                range(12)))
        self.assertEqual(sum(not replayed for _, replayed in results), 1)
        first = results[0][0]
        self.assertTrue(all(result == first for result, _ in results))
        with ThreadPoolExecutor(max_workers=6) as pool:
            more = list(pool.map(
                lambda n: self.call("fetch_experiment_page",
                                    {"experiment_id": "EXP-1", "page_index": 0}, f"page-0-{n}"),
                range(8)))
        self.assertTrue(all(result["pairs"] == first["pairs"] for result, _ in more))
        tally, _ = self.call("experiment_results", {"experiment_id": "EXP-1"})
        self.assertEqual(len(tally["pairs"]), 1)
        shown = [slot["part_code"] for slot in tally["pairs"][0]["slots"].values()]
        self.assertEqual(len(shown), len(set(shown)))

    def test_concurrent_confirmation_retries_record_once(self):
        self.call("fetch_experiment_page", {"experiment_id": "EXP-1", "page_index": 0}, "page-0")
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda _: self.call("confirm_selection",
                                    {"experiment_id": "EXP-1", "part_code": "ROLLER-C",
                                     "repair_ref": "WO-1"}, "confirm-1"),
                range(10)))
        self.assertEqual(sum(not replayed for _, replayed in results), 1)
        tally, _ = self.call("experiment_results", {"experiment_id": "EXP-1"})
        self.assertEqual(len(tally["scores"]), 1)
        self.assertEqual(tally["scores"][0]["confirmation_ids"], [results[0][0]["confirmation_id"]])
        with self.assertRaises(ServiceError) as caught:
            self.call("confirm_selection", {"experiment_id": "EXP-1", "part_code": "ROLLER-A",
                                            "repair_ref": "WO-1"}, "confirm-2")
        self.assertEqual(caught.exception.status, 409)

    def test_results_always_read_current_state(self):
        self.call("fetch_experiment_page", {"experiment_id": "EXP-1", "page_index": 0}, "page-0")
        first, _ = self.call("experiment_results", {"experiment_id": "EXP-1"}, "read-1")
        self.call("confirm_selection", {"experiment_id": "EXP-1", "part_code": "ROLLER-C"}, "c-1")
        second, replayed = self.call("experiment_results", {"experiment_id": "EXP-1"}, "read-1")
        self.assertFalse(replayed)
        self.assertEqual(len(first["scores"]), 0)
        self.assertEqual(len(second["scores"]), 1)
