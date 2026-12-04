"""Review directed supersession paths between mechanically similar parts."""
from collections import deque

from . import catalog

MAX_HOPS = 4


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS replacement_route (
            route_id TEXT PRIMARY KEY,
            prior_part TEXT NOT NULL REFERENCES replacement_part(part_code),
            next_part TEXT NOT NULL REFERENCES replacement_part(part_code),
            bulletin TEXT NOT NULL,
            active INTEGER NOT NULL CHECK(active IN (0, 1)),
            route_revision INTEGER NOT NULL CHECK(route_revision > 0),
            UNIQUE(prior_part,next_part)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS active_route_origin ON replacement_route(prior_part, active, next_part)")


def load(db, route_id):
    route_id = catalog.code(route_id, "route_id")
    row = db.execute("SELECT * FROM replacement_route WHERE route_id=?", (route_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown supersession route.")
    result = dict(row)
    result["active"] = bool(result["active"])
    return result


def _outgoing(db, part_code):
    return db.execute(
        "SELECT * FROM replacement_route WHERE prior_part=? AND active=1 ORDER BY next_part,route_id",
        (part_code,),
    ).fetchall()


def _reaches(db, start, goal):
    work = [start]
    observed = {start}
    while work:
        candidate = work.pop()
        if candidate == goal:
            return True
        for row in _outgoing(db, candidate):
            successor = row["next_part"]
            if successor not in observed:
                observed.add(successor)
                work.append(successor)
    return False


def link(db, data):
    route_id = catalog.code(data.get("route_id"), "route_id")
    prior = catalog.get_part(db, data.get("prior_part"))
    successor = catalog.get_part(db, data.get("next_part"))
    bulletin = catalog.label(data.get("bulletin"), "bulletin")
    if prior["category"] != successor["category"] or prior["interface"] != successor["interface"]:
        raise ValueError("Supersession needs a shared category and physical interface.")
    if prior["part_code"] == successor["part_code"] or _reaches(db, successor["part_code"], prior["part_code"]):
        raise ValueError("A supersession route would create a cycle.")
    db.execute("INSERT INTO replacement_route VALUES(?,?,?,?,1,1)",
               (route_id, prior["part_code"], successor["part_code"], bulletin))
    return load(db, route_id)


def set_active(db, route_id, active, revision):
    row = load(db, route_id)
    revision = catalog.number(revision, "expected_revision", 1, 999_999)
    if type(active) is not bool:
        raise ValueError("active must be a boolean.")
    if revision != row["route_revision"]:
        raise ValueError("Supersession revision is stale.")
    if active == row["active"]:
        raise ValueError("Supersession route state did not change.")
    if active and _reaches(db, row["next_part"], row["prior_part"]):
        raise ValueError("Restoring this supersession route would create a cycle.")
    db.execute("UPDATE replacement_route SET active=?,route_revision=? WHERE route_id=?",
               (active, revision + 1, row["route_id"]))
    return load(db, route_id)


def walk(db, prior_part, max_hops):
    origin = catalog.get_part(db, prior_part)
    max_hops = catalog.number(max_hops, "max_hops", 1, MAX_HOPS)
    start = origin["part_code"]
    queue = deque([(start, [], [])])
    observed = {start}
    result = {}
    while queue:
        part_code, route, bulletins = queue.popleft()
        if len(route) >= max_hops:
            continue
        for edge in _outgoing(db, part_code):
            successor = edge["next_part"]
            if successor in observed:
                continue
            observed.add(successor)
            distance_route = [*route, edge["route_id"]]
            new_bulletins = [*bulletins, edge["bulletin"]]
            result[successor] = {"route_ids": distance_route, "bulletins": new_bulletins, "hops": len(distance_route)}
            queue.append((successor, distance_route, new_bulletins))
    return result


def trace(db, prior_part, max_hops):
    paths = walk(db, prior_part, max_hops)
    return {
        "prior_part": prior_part,
        "path_count": len(paths),
        "alternatives": [
            {"part_code": part, **record}
            for part, record in sorted(paths.items(), key=lambda pair: (pair[1]["hops"], pair[0]))
        ],
    }


def inbound(db, part_code, include_inactive=False):
    part = catalog.get_part(db, part_code)
    if type(include_inactive) is not bool:
        raise ValueError("include_inactive must be a boolean.")
    conditions = "" if include_inactive else " AND active=1"
    rows = db.execute(
        "SELECT route_id FROM replacement_route WHERE next_part=?" + conditions + " ORDER BY prior_part, route_id",
        (part["part_code"],),
    ).fetchall()
    return {"part_code": part["part_code"], "routes": [load(db, row["route_id"]) for row in rows]}


def terminal_routes(db, prior_part, max_hops):
    paths = walk(db, prior_part, max_hops)
    terminal, depth_limited = [], []
    for code, route in sorted(paths.items(), key=lambda item: (item[1]["hops"], item[0])):
        successors = _outgoing(db, code)
        if not successors:
            status = catalog.get_part(db, code)["status"]
            terminal.append({"part_code": code, "inventory_status": status, **route})
        elif any(row["next_part"] not in paths for row in successors):
            depth_limited.append({"part_code": code, **route})
    return {"prior_part": prior_part, "terminal_routes": terminal, "depth_limited_routes": depth_limited}
