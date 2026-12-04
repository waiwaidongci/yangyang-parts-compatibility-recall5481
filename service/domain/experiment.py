"""Pair evidence-first and distance-first rankings over one shared recall snapshot."""
from . import catalog, retrieval

SIDES = ("evidence", "distance")
NO_ROUTE_HOPS = 100  # Same sentinel as policy.ranking for candidates without a route.


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS recall_experiment(
            experiment_id TEXT PRIMARY KEY,
            model_code TEXT NOT NULL REFERENCES printer_model(model_code),
            installed_part TEXT NOT NULL REFERENCES replacement_part(part_code),
            category TEXT NOT NULL,
            max_hops INTEGER NOT NULL,
            minimum_confidence TEXT,
            page_size INTEGER NOT NULL CHECK(page_size > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS experiment_pool(
            experiment_id TEXT NOT NULL REFERENCES recall_experiment(experiment_id),
            part_code TEXT NOT NULL REFERENCES replacement_part(part_code),
            confidence TEXT NOT NULL,
            evidence_score INTEGER NOT NULL,
            hops INTEGER,
            evidence_rank INTEGER NOT NULL,
            distance_rank INTEGER NOT NULL,
            PRIMARY KEY(experiment_id, part_code)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS experiment_impression(
            impression_id INTEGER PRIMARY KEY,
            experiment_id TEXT NOT NULL REFERENCES recall_experiment(experiment_id),
            pair_index INTEGER NOT NULL CHECK(pair_index >= 0),
            side TEXT NOT NULL CHECK(side IN ('evidence','distance')),
            part_code TEXT NOT NULL REFERENCES replacement_part(part_code),
            shown_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(experiment_id, pair_index, side),
            UNIQUE(experiment_id, part_code)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS experiment_confirmation(
            confirmation_id INTEGER PRIMARY KEY,
            experiment_id TEXT NOT NULL REFERENCES recall_experiment(experiment_id),
            impression_id INTEGER NOT NULL REFERENCES experiment_impression(impression_id),
            repair_ref TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(experiment_id, repair_ref)
        )
    """)


def load(db, experiment_id):
    experiment_id = catalog.code(experiment_id, "experiment_id")
    row = db.execute("SELECT * FROM recall_experiment WHERE experiment_id=?", (experiment_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown recall experiment.")
    return dict(row)


def create(db, data):
    experiment_id = catalog.code(data.get("experiment_id"), "experiment_id")
    page_size = catalog.number(data.get("page_size", 3), "page_size", 1, 20)
    if "installed_part" not in data:
        raise ValueError("Experiments compare replacement distance and need an installed part.")
    recall_input = {name: data[name] for name in
                    ("printer", "installed_part", "category", "limit", "max_hops", "minimum_confidence")
                    if name in data}
    review = retrieval.recall(db, recall_input)
    candidates = review["candidates"]
    if not candidates:
        raise ValueError("Experiment needs at least one compatible candidate.")
    by_distance = sorted(candidates, key=lambda fit: (
        fit["route"]["hops"] if fit["route"] is not None else NO_ROUTE_HOPS, fit["part_code"]))
    distance_rank = {fit["part_code"]: rank for rank, fit in enumerate(by_distance)}
    db.execute("""
        INSERT INTO recall_experiment(experiment_id,model_code,installed_part,category,max_hops,minimum_confidence,page_size)
        VALUES(?,?,?,?,?,?,?)
    """, (experiment_id, review["model_code"], review["installed_part"], review["category"],
          recall_input.get("max_hops", 2), recall_input.get("minimum_confidence"), page_size))
    for rank, fit in enumerate(candidates):
        db.execute("""
            INSERT INTO experiment_pool(experiment_id,part_code,confidence,evidence_score,hops,evidence_rank,distance_rank)
            VALUES(?,?,?,?,?,?,?)
        """, (experiment_id, fit["part_code"], fit["confidence"], fit["evidence_score"],
              fit["route"]["hops"] if fit["route"] is not None else None, rank,
              distance_rank[fit["part_code"]]))
    return {
        "experiment_id": experiment_id,
        "model_code": review["model_code"],
        "matched_alias": review["matched_alias"],
        "installed_part": review["installed_part"],
        "category": review["category"],
        "page_size": page_size,
        "pool_size": len(candidates),
        "evidence_order": [fit["part_code"] for fit in candidates],
        "distance_order": [fit["part_code"] for fit in by_distance],
    }


def _first_pick(pair_index):
    return SIDES[pair_index % 2]


def _pick_order(pair_index):
    return SIDES if pair_index % 2 == 0 else (SIDES[1], SIDES[0])


def _pool_state(db, experiment_id):
    rows = db.execute("""
        SELECT e.part_code, e.evidence_rank, e.distance_rank, p.status
        FROM experiment_pool AS e JOIN replacement_part AS p ON p.part_code=e.part_code
        WHERE e.experiment_id=?
    """, (experiment_id,)).fetchall()
    orders = {
        "evidence": [row["part_code"] for row in sorted(rows, key=lambda row: row["evidence_rank"])],
        "distance": [row["part_code"] for row in sorted(rows, key=lambda row: row["distance_rank"])],
    }
    statuses = {row["part_code"]: row["status"] for row in rows}
    return orders, statuses


def _ensure_pairs(db, experiment, pair_count):
    experiment_id = experiment["experiment_id"]
    orders, statuses = _pool_state(db, experiment_id)
    shown = set()
    filled = set()
    for row in db.execute("SELECT pair_index,side,part_code FROM experiment_impression WHERE experiment_id=?",
                          (experiment_id,)):
        shown.add(row["part_code"])
        filled.add((row["pair_index"], row["side"]))
    for pair_index in range(pair_count):
        if not any(part not in shown and statuses[part] == "available" for part in orders["evidence"]):
            break  # Nothing showable remains, so later pairs cannot fill either.
        for side in _pick_order(pair_index):
            if (pair_index, side) in filled:
                continue
            for part_code in orders[side]:
                if part_code not in shown and statuses[part_code] == "available":
                    db.execute("""
                        INSERT INTO experiment_impression(experiment_id,pair_index,side,part_code)
                        VALUES(?,?,?,?)
                    """, (experiment_id, pair_index, side, part_code))
                    shown.add(part_code)
                    filled.add((pair_index, side))
                    break


def _pair_view(db, experiment, first_pair, pair_count):
    rows = db.execute("""
        SELECT * FROM experiment_impression
        WHERE experiment_id=? AND pair_index>=? AND pair_index<?
        ORDER BY pair_index,side
    """, (experiment["experiment_id"], first_pair, first_pair + pair_count)).fetchall()
    slots = {}
    for row in rows:
        slots.setdefault(row["pair_index"], {})[row["side"]] = {
            "impression_id": row["impression_id"],
            "part_code": row["part_code"],
            "shown_at": row["shown_at"],
        }
    pairs = []
    for pair_index in range(first_pair, first_pair + pair_count):
        filled = slots.get(pair_index, {})
        pairs.append({
            "pair_index": pair_index,
            "first_pick": _first_pick(pair_index),
            "complete": all(side in filled for side in SIDES),
            "slots": {side: filled.get(side) for side in SIDES},
        })
    return pairs


def _has_more(db, experiment_id):
    row = db.execute("""
        SELECT 1 FROM experiment_pool AS e JOIN replacement_part AS p ON p.part_code=e.part_code
        WHERE e.experiment_id=? AND p.status='available' AND NOT EXISTS(
            SELECT 1 FROM experiment_impression AS i
            WHERE i.experiment_id=e.experiment_id AND i.part_code=e.part_code)
        LIMIT 1
    """, (experiment_id,)).fetchone()
    return row is not None


def fetch_page(db, data):
    experiment = load(db, data.get("experiment_id"))
    page_index = catalog.number(data.get("page_index"), "page_index", 0, 999)
    page_size = experiment["page_size"]
    _ensure_pairs(db, experiment, (page_index + 1) * page_size)
    return {
        "experiment_id": experiment["experiment_id"],
        "page_index": page_index,
        "page_size": page_size,
        "pairs": _pair_view(db, experiment, page_index * page_size, page_size),
        "has_more": _has_more(db, experiment["experiment_id"]),
    }


def confirm(db, data):
    experiment = load(db, data.get("experiment_id"))
    part_code = catalog.code(data.get("part_code"), "part_code")
    repair_ref = data.get("repair_ref")
    if repair_ref is not None:
        repair_ref = catalog.label(repair_ref, "repair_ref", 100)
    experiment_id = experiment["experiment_id"]
    impression = db.execute(
        "SELECT * FROM experiment_impression WHERE experiment_id=? AND part_code=?",
        (experiment_id, part_code)).fetchone()
    if impression is None:
        raise ValueError("Part was not shown in this experiment.")
    cursor = db.execute(
        "INSERT INTO experiment_confirmation(experiment_id,impression_id,repair_ref) VALUES(?,?,?)",
        (experiment_id, impression["impression_id"], repair_ref))
    partner = db.execute(
        "SELECT 1 FROM experiment_impression WHERE experiment_id=? AND pair_index=? AND side<>?",
        (experiment_id, impression["pair_index"], impression["side"])).fetchone()
    complete = partner is not None
    return {
        "experiment_id": experiment_id,
        "confirmation_id": cursor.lastrowid,
        "impression_id": impression["impression_id"],
        "pair_index": impression["pair_index"],
        "side": impression["side"],
        "part_code": part_code,
        "pair_complete": complete,
        "scored": complete,
    }


def results(db, data):
    experiment = load(db, data.get("experiment_id"))
    experiment_id = experiment["experiment_id"]
    impressions = db.execute(
        "SELECT * FROM experiment_impression WHERE experiment_id=? ORDER BY pair_index,side",
        (experiment_id,)).fetchall()
    confirmations = db.execute(
        "SELECT * FROM experiment_confirmation WHERE experiment_id=? ORDER BY confirmation_id",
        (experiment_id,)).fetchall()
    by_impression = {}
    for row in confirmations:
        by_impression.setdefault(row["impression_id"], []).append(dict(row))
    slots = {}
    for row in impressions:
        slots.setdefault(row["pair_index"], {})[row["side"]] = {
            "impression_id": row["impression_id"],
            "part_code": row["part_code"],
            "shown_at": row["shown_at"],
            "confirmations": [
                {"confirmation_id": item["confirmation_id"], "repair_ref": item["repair_ref"],
                 "created_at": item["created_at"]}
                for item in by_impression.get(row["impression_id"], [])
            ],
        }
    pairs = []
    scores = []
    sides = {side: {"shown": 0, "scored_pairs": 0, "selected": 0, "pending_confirmations": 0}
             for side in SIDES}
    for pair_index in sorted(slots):
        filled = slots[pair_index]
        complete = all(side in filled for side in SIDES)
        if complete:
            for side in SIDES:
                sides[side]["scored_pairs"] += 1
        for side, entry in filled.items():
            sides[side]["shown"] += 1
            if complete and entry["confirmations"]:
                sides[side]["selected"] += 1
                scores.append({
                    "pair_index": pair_index,
                    "side": side,
                    "part_code": entry["part_code"],
                    "impression_id": entry["impression_id"],
                    "shown_at": entry["shown_at"],
                    "confirmation_ids": [item["confirmation_id"] for item in entry["confirmations"]],
                })
            elif not complete:
                sides[side]["pending_confirmations"] += len(entry["confirmations"])
        pairs.append({
            "pair_index": pair_index,
            "first_pick": _first_pick(pair_index),
            "complete": complete,
            "slots": {side: filled.get(side) for side in SIDES},
        })
    pool_size = db.execute("SELECT COUNT(*) AS n FROM experiment_pool WHERE experiment_id=?",
                           (experiment_id,)).fetchone()["n"]
    return {
        "experiment_id": experiment_id,
        "model_code": experiment["model_code"],
        "installed_part": experiment["installed_part"],
        "category": experiment["category"],
        "page_size": experiment["page_size"],
        "pool_size": pool_size,
        "created_at": experiment["created_at"],
        "pairs": pairs,
        "sides": sides,
        "scores": scores,
    }
