"""Track versioned fitment decisions with source and generation constraints."""
from . import catalog

SOURCE_TYPES = ("manufacturer", "bench", "field")
SCOPES = ("model", "series")
OUTCOMES = ("fits", "blocks", "withdrawn")


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS fitment_note (
            serial INTEGER PRIMARY KEY,
            note_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            part_code TEXT NOT NULL REFERENCES replacement_part(part_code),
            scope TEXT NOT NULL,
            target TEXT NOT NULL,
            minimum_generation INTEGER,
            maximum_generation INTEGER,
            source TEXT NOT NULL,
            reference TEXT NOT NULL,
            outcome TEXT NOT NULL,
            explanation TEXT NOT NULL,
            UNIQUE(note_id, revision)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS fitment_scope ON fitment_note(part_code,scope,target,serial)")


def latest(db, note_id):
    identifier = catalog.code(note_id, "note_id")
    row = db.execute("SELECT * FROM fitment_note WHERE note_id=? ORDER BY revision DESC LIMIT 1",
                     (identifier,)).fetchone()
    return dict(row) if row else None


def _bounds(scope, lower, upper):
    if scope == "model" and (lower is not None or upper is not None):
        raise ValueError("Generation bounds apply to series evidence.")
    if lower is not None:
        lower = catalog.number(lower, "minimum_generation", 1, 99)
    if upper is not None:
        upper = catalog.number(upper, "maximum_generation", 1, 99)
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("Generation range is reversed.")
    return lower, upper


def _subject(db, data):
    scope = catalog.choice(data.get("scope"), "scope", SCOPES)
    target = catalog.code(data.get("target"), "target")
    if scope == "model":
        row = db.execute("SELECT 1 FROM printer_model WHERE model_code=?", (target,)).fetchone()
        if row is None:
            raise ValueError("Fitment target must be a canonical model code.")
    elif not catalog.series_exists(db, target):
        raise ValueError("Unknown printer series.")
    lower, upper = _bounds(scope, data.get("minimum_generation"), data.get("maximum_generation"))
    part = catalog.get_part(db, data.get("part_code"))
    return {
        "part_code": part["part_code"],
        "scope": scope,
        "target": target,
        "minimum_generation": lower,
        "maximum_generation": upper,
        "source": catalog.choice(data.get("source"), "source", SOURCE_TYPES),
        "reference": catalog.label(data.get("reference"), "reference", 100),
    }


def write(db, data):
    identifier = catalog.code(data.get("note_id"), "note_id")
    subject = _subject(db, data)
    outcome = catalog.choice(data.get("outcome"), "outcome", OUTCOMES)
    explanation = catalog.label(data.get("explanation"), "explanation", 250)
    expected = catalog.number(data.get("expected_revision"), "expected_revision", 0, 999_999)
    previous = latest(db, identifier)
    last_revision = previous["revision"] if previous else 0
    if expected != last_revision:
        raise ValueError("Fitment evidence revision is stale.")
    if previous is None and outcome == "withdrawn":
        raise ValueError("An initial evidence record cannot be withdrawn.")
    if previous is not None:
        if any(previous[field] != value for field, value in subject.items()):
            raise ValueError("Use a new evidence code for a different source or coverage.")
        if previous["outcome"] == outcome and previous["explanation"] == explanation:
            raise ValueError("An evidence revision needs a changed outcome or explanation.")
    row = db.execute("""
        INSERT INTO fitment_note(note_id,revision,part_code,scope,target,minimum_generation,maximum_generation,
            source,reference,outcome,explanation) VALUES(?,?,?,?,?,?,?,?,?,?,?)
    """, (identifier, last_revision + 1, *subject.values(), outcome, explanation))
    return {"serial": row.lastrowid, "note_id": identifier, "revision": last_revision + 1,
            **subject, "outcome": outcome, "explanation": explanation}


def history(db, note_id, after_revision=0, limit=25):
    identifier = catalog.code(note_id, "note_id")
    catalog.number(after_revision, "after_revision", 0, 999_999)
    limit = catalog.number(limit, "limit", 1, 100)
    if latest(db, identifier) is None:
        raise ValueError("Unknown fitment evidence.")
    rows = [dict(row) for row in db.execute(
        "SELECT * FROM fitment_note WHERE note_id=? AND revision>? ORDER BY revision LIMIT ?",
        (identifier, after_revision, limit + 1),
    )]
    return {"note_id": identifier, "revisions": rows[:limit],
            "next_after_revision": rows[limit - 1]["revision"] if len(rows) > limit else None}


def applicable(db, printer, part_code=None):
    constraints = [
        "((n.scope='model' AND n.target=?) OR (n.scope='series' AND n.target=?))",
        "(n.minimum_generation IS NULL OR n.minimum_generation<=?)",
        "(n.maximum_generation IS NULL OR n.maximum_generation>=?)",
        "n.outcome!='withdrawn'",
    ]
    params = [printer["model_code"], printer["series"], printer["generation"], printer["generation"]]
    if part_code is not None:
        constraints.append("n.part_code=?")
        params.append(catalog.code(part_code, "part_code"))
    return [dict(row) for row in db.execute("""
        SELECT n.* FROM fitment_note AS n
        INNER JOIN (SELECT note_id, MAX(serial) AS serial FROM fitment_note GROUP BY note_id) AS latest
          ON latest.serial=n.serial
        WHERE """ + " AND ".join(constraints) + " ORDER BY n.part_code, n.note_id", params)]


def coverage(db, data):
    part = catalog.get_part(db, data.get("part_code"))
    rows = db.execute("""
        SELECT n.scope, n.outcome, COUNT(*) AS count FROM fitment_note AS n
        INNER JOIN (SELECT note_id, MAX(serial) AS serial FROM fitment_note GROUP BY note_id) AS latest
          ON latest.serial=n.serial
        WHERE n.part_code=? GROUP BY n.scope, n.outcome ORDER BY n.scope, n.outcome
    """, (part["part_code"],))
    return {"part_code": part["part_code"], "coverage": [dict(row) for row in rows]}


def affected_models(db, note_id):
    row = latest(db, note_id)
    if row is None:
        raise ValueError("Unknown fitment evidence.")
    if row["scope"] == "model":
        models = [row["target"]]
    else:
        models = [item["model_code"] for item in db.execute(
            "SELECT model_code FROM printer_model WHERE series=? AND generation BETWEEN ? AND ?"
            " ORDER BY generation, model_code",
            (row["target"], row["minimum_generation"] or 1, row["maximum_generation"] or 99),
        )]
    return {"note_id": row["note_id"], "outcome": row["outcome"], "covered_models": models}
