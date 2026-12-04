"""Evaluate simulated fitment using physical exclusions and independent evidence."""
from . import catalog

SOURCE_WEIGHT = {"manufacturer": 4, "bench": 3, "field": 1}
SCOPE_WEIGHT = {"model": 3, "series": 1}
CONFIDENCE_ORDER = {"model_confirmed": 3, "series_confirmed": 2, "unconfirmed": 1}
EVIDENCE_FIELDS = ("note_id", "revision", "target", "scope", "source", "reference", "outcome",
                   "minimum_generation", "maximum_generation", "explanation")


def _public_note(row):
    return {name: row[name] for name in EVIDENCE_FIELDS}


def _unique(notes):
    observed = {}
    for note in notes:
        signature = (note["scope"], note["source"], note["reference"], note["outcome"])
        previous = observed.get(signature)
        if previous is None or (note["revision"], note["note_id"]) > (previous["revision"], previous["note_id"]):
            observed[signature] = note
    return sorted(observed.values(), key=lambda note: (
        -SCOPE_WEIGHT[note["scope"]], -SOURCE_WEIGHT[note["source"]], note["note_id"],
    ))


def _physical(printer, part, installed):
    errors = []
    if part["status"] != "available":
        errors.append(f"inventory_{part['status']}")
    if part["region"] not in (printer["region"], "GLOBAL"):
        errors.append("region_mismatch")
    if installed is not None:
        if part["part_code"] == installed["part_code"]:
            errors.append("same_as_installed")
        if part["category"] != installed["category"]:
            errors.append("category_mismatch")
        if part["interface"] != installed["interface"]:
            errors.append("interface_mismatch")
    return errors


def _assessment(notes):
    positive = [note for note in notes if note["outcome"] == "fits"]
    negative = [note for note in notes if note["outcome"] == "blocks"]
    strong_negative = any(note["source"] in ("manufacturer", "bench") for note in negative)
    model_positive = [note for note in positive
                      if note["scope"] == "model" and note["source"] in ("manufacturer", "bench")]
    series_positive = [note for note in positive
                       if note["scope"] == "series" and note["source"] == "manufacturer"]
    return positive, negative, strong_negative, model_positive, series_positive


def _status(exclusions, positive, negative, strong_negative, model_positive, series_positive):
    if strong_negative:
        exclusions = [*exclusions, "documented_exclusion"]
    if exclusions:
        return "blocked", None, exclusions
    if negative:
        return "needs_review", "unconfirmed", ["unresolved_field_report"]
    if model_positive:
        return "compatible", "model_confirmed", []
    if series_positive:
        return "compatible", "series_confirmed", []
    cause = "evidence_too_weak" if positive else "no_applicable_evidence"
    return "needs_review", "unconfirmed", [cause]


def assess(printer, part, notes, installed=None):
    notes = _unique(notes)
    exclusions = _physical(printer, part, installed)
    positive, negative, strong_negative, model_positive, series_positive = _assessment(notes)
    outcome, confidence, reasons = _status(exclusions, positive, negative, strong_negative,
                                            model_positive, series_positive)
    score = 0
    if outcome == "compatible":
        approved = model_positive if model_positive else series_positive
        score = max(SOURCE_WEIGHT[note["source"]] * SCOPE_WEIGHT[note["scope"]] for note in approved)
        score += min(3, len(approved) - 1)
    return {
        "part_code": part["part_code"],
        "decision": outcome,
        "confidence": confidence,
        "evidence_score": score,
        "reasons": reasons,
        "supports": [_public_note(row) for row in positive],
        "exclusions": [_public_note(row) for row in negative],
    }


def ranking(fit, route=None):
    confidence = CONFIDENCE_ORDER.get(fit["confidence"], 0)
    hops = route["hops"] if route is not None else 100
    return (-confidence, -fit["evidence_score"], hops, fit["part_code"])


def source_breakdown(notes):
    distinct = _unique(notes)
    groups = []
    for scope in ("model", "series"):
        for source in SOURCE_WEIGHT:
            selection = [note for note in distinct if note["scope"] == scope and note["source"] == source]
            if selection:
                positive = sum(row["outcome"] == "fits" for row in selection)
                negative = sum(row["outcome"] == "blocks" for row in selection)
                groups.append({"scope": scope, "source": source, "supports": positive, "blocks": negative})
    return groups


def required_match(raw):
    if raw is None:
        return None
    return catalog.choice(raw, "minimum_confidence", ("model_confirmed", "series_confirmed"))


def meets_confidence(fit, required):
    if required is None:
        return True
    return CONFIDENCE_ORDER.get(fit["confidence"], 0) >= CONFIDENCE_ORDER[required]


def explanation(printer, part, notes, installed=None):
    decision = assess(printer, part, notes, installed)
    return {
        **decision,
        "printer": printer["model_code"],
        "mechanical_checks": {
            "category_match": installed is None or part["category"] == installed["category"],
            "interface_match": installed is None or part["interface"] == installed["interface"],
            "matched_region": part["region"] in (printer["region"], "GLOBAL"),
            "available": part["status"] == "available",
        },
        "source_breakdown": source_breakdown(notes),
    }


def confidence_exclusion(fit, required):
    if fit["decision"] != "compatible":
        return fit
    if meets_confidence(fit, required):
        return None
    return {
        **fit,
        "required_confidence": required,
        "reasons": ["below_required_confidence"],
    }
