"""Register printer identifiers, aliases, and replacement part specifications."""
import re
import unicodedata

CATEGORIES = ("roller", "fuser", "tray", "feed_sensor", "maintenance_kit")
REGIONS = ("APAC", "EU", "NA")
STATES = ("available", "retired", "hold")
CODE_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9-]{0,39}\Z")


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS printer_model (
            model_code TEXT PRIMARY KEY,
            series TEXT NOT NULL,
            region TEXT NOT NULL,
            generation INTEGER NOT NULL CHECK(generation > 0)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS printer_alias (
            lookup TEXT PRIMARY KEY,
            display TEXT NOT NULL,
            model_code TEXT NOT NULL REFERENCES printer_model(model_code)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS replacement_part (
            part_code TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            interface TEXT NOT NULL,
            region TEXT NOT NULL,
            status TEXT NOT NULL,
            lifecycle_revision INTEGER NOT NULL
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS replacement_category ON replacement_part(category, interface, part_code)")
    db.execute("CREATE INDEX IF NOT EXISTS printer_series ON printer_model(series, generation)")


def code(value, field):
    if not isinstance(value, str) or not CODE_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be an uppercase identifier.")
    return value


def number(value, field, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field} must be an integer between {minimum} and {maximum}.")
    return value


def choice(value, field, allowed):
    if value not in allowed:
        raise ValueError(f"{field} must be one of {', '.join(allowed)}.")
    return value


def label(value, field, maximum=120):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or not value.strip().isprintable():
        raise ValueError(f"{field} must contain between 1 and {maximum} printable characters.")
    return value.strip()


def alias_key(raw):
    text = label(raw, "model alias", 80)
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = "".join(character for character in normalized if character.isalnum())
    if not normalized or len(normalized) > 100:
        raise ValueError("Model alias needs letters or numbers and a bounded normalized length.")
    return normalized


def alias_list(raw):
    if not isinstance(raw, list) or len(raw) > 20:
        raise ValueError("aliases must be a list of at most 20 labels.")
    return {alias_key(value): label(value, "model alias", 80) for value in raw}


def register_model(db, data):
    model = code(data.get("model_code"), "model_code")
    series = code(data.get("series"), "series")
    region = choice(data.get("region"), "region", REGIONS)
    generation = number(data.get("generation"), "generation", 1, 99)
    aliases = alias_list(data.get("aliases", []))
    aliases[alias_key(model)] = model
    collisions = [name for name in aliases if db.execute("SELECT 1 FROM printer_alias WHERE lookup=?", (name,)).fetchone()]
    if collisions:
        raise ValueError(f"Model lookup already used: {', '.join(sorted(collisions))}.")
    db.execute("INSERT INTO printer_model VALUES(?,?,?,?)", (model, series, region, generation))
    db.executemany("INSERT INTO printer_alias(lookup,display,model_code) VALUES(?,?,?)",
                   [(lookup, display, model) for lookup, display in sorted(aliases.items())])
    return {"model_code": model, "series": series, "region": region, "generation": generation,
            "aliases": sorted(aliases.values())}


def resolve_model(db, query):
    lookup = alias_key(query)
    row = db.execute("""
        SELECT m.*, a.display AS matched_alias FROM printer_alias AS a JOIN printer_model AS m USING(model_code)
        WHERE a.lookup=?
    """, (lookup,)).fetchone()
    if row is None:
        raise ValueError("Unknown printer model or alias.")
    return dict(row)


def register_part(db, data):
    record = {
        "part_code": code(data.get("part_code"), "part_code"),
        "category": choice(data.get("category"), "category", CATEGORIES),
        "interface": code(data.get("interface"), "interface"),
        "region": choice(data.get("region", "GLOBAL"), "region", REGIONS + ("GLOBAL",)),
        "status": choice(data.get("status", "available"), "status", STATES),
        "lifecycle_revision": 1,
    }
    db.execute("INSERT INTO replacement_part VALUES(?,?,?,?,?,?)", tuple(record.values()))
    return record


def get_part(db, part_code):
    key = code(part_code, "part_code")
    row = db.execute("SELECT * FROM replacement_part WHERE part_code=?", (key,)).fetchone()
    if row is None:
        raise ValueError("Unknown replacement part.")
    return dict(row)


def set_status(db, part_code, current_revision, status):
    part = get_part(db, part_code)
    revision = number(current_revision, "expected_revision", 1, 999_999)
    new_status = choice(status, "status", STATES)
    if revision != part["lifecycle_revision"]:
        raise ValueError("Part lifecycle revision is stale.")
    if new_status == part["status"]:
        raise ValueError("Part lifecycle status did not change.")
    db.execute("UPDATE replacement_part SET status=?, lifecycle_revision=? WHERE part_code=?",
               (new_status, revision + 1, part["part_code"]))
    return get_part(db, part["part_code"])


def matching_parts(db, category, interface=None):
    category = choice(category, "category", CATEGORIES)
    params = (category,)
    extra = ""
    if interface is not None:
        extra = " AND interface=?"
        params += (code(interface, "interface"),)
    return [dict(row) for row in db.execute("SELECT * FROM replacement_part WHERE category=?" + extra +
                                            " ORDER BY part_code", params)]


def series_exists(db, series):
    series = code(series, "series")
    return bool(db.execute("SELECT 1 FROM printer_model WHERE series=? LIMIT 1", (series,)).fetchone())
