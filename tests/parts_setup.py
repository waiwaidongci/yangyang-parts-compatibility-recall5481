from sqlite3 import Row, connect
from unittest import TestCase

from service.domain import catalog, records, substitution, workflow


def model(code="NX-100", **patch):
    return {"model_code": code, "series": "NX", "region": "EU", "generation": 2, **patch}


def part(code="ROLLER-A", **patch):
    return {"part_code": code, "category": "roller", "interface": "FEED-14", **patch}


def note(code="N-1", **patch):
    return {"note_id": code, "part_code": "ROLLER-A", "scope": "model", "target": "NX-100",
            "source": "manufacturer", "reference": "SVC-NX-42", "outcome": "fits",
            "explanation": "Approved for this feed assembly.", "expected_revision": 0, **patch}


def route(code, prior="ROLLER-OLD", successor="ROLLER-A"):
    return {"route_id": code, "prior_part": prior, "next_part": successor, "bulletin": f"SPARE-{code}"}


class PartsCase(TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.db.row_factory = Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.db.close)
        workflow.configure(self.db)

    def add_model(self, code="NX-100", **patch):
        return catalog.register_model(self.db, model(code, **patch))

    def add_part(self, code="ROLLER-A", **patch):
        return catalog.register_part(self.db, part(code, **patch))

    def add_evidence(self, code="N-1", **patch):
        return records.write(self.db, note(code, **patch))

    def add_route(self, code, prior="ROLLER-OLD", successor="ROLLER-A"):
        return substitution.link(self.db, route(code, prior, successor))
