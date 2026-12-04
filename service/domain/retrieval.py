"""Recall alternatives from catalog specs and return reviewable evidence."""
from collections import Counter, defaultdict

from . import catalog, policy, records, substitution


def _request(db, data):
    printer = catalog.resolve_model(db, data.get("printer"))
    installed = catalog.get_part(db, data["installed_part"]) if "installed_part" in data else None
    category = data.get("category") if installed is None else installed["category"]
    category = catalog.choice(category, "category", catalog.CATEGORIES)
    if installed is not None and "category" in data and data["category"] != category:
        raise ValueError("Search category disagrees with the installed part.")
    restrict_to_route = data.get("route_only", False)
    if type(restrict_to_route) is not bool:
        raise ValueError("route_only must be a boolean.")
    if restrict_to_route and installed is None:
        raise ValueError("Select an installed part to use route-only search.")
    limit = catalog.number(data.get("limit", 10), "limit", 1, 50)
    max_hops = catalog.number(data.get("max_hops", 2), "max_hops", 1, substitution.MAX_HOPS)
    required = policy.required_match(data.get("minimum_confidence"))
    return printer, installed, category, restrict_to_route, limit, max_hops, required


def _group_notes(db, printer):
    by_part = defaultdict(list)
    for note in records.applicable(db, printer):
        by_part[note["part_code"]].append(note)
    return by_part


def _review(db, data):
    printer, installed, category, restrict_to_route, limit, max_hops, required = _request(db, data)
    routes = substitution.walk(db, installed["part_code"], max_hops) if installed is not None else {}
    grouped = _group_notes(db, printer)
    interface = installed["interface"] if installed else None
    evaluated = [
        {**policy.assess(printer, part, grouped.get(part["part_code"], []), installed),
         "route": routes.get(part["part_code"]), "region": part["region"], "interface": part["interface"]}
        for part in catalog.matching_parts(db, category, interface)
        if (installed is None or part["part_code"] != installed["part_code"])
        and (not restrict_to_route or part["part_code"] in routes)
    ]
    evaluated.sort(key=lambda fit: policy.ranking(fit, fit["route"]))
    counts = Counter(fit["decision"] for fit in evaluated)
    return {
        "model_code": printer["model_code"],
        "matched_alias": printer["matched_alias"],
        "category": category,
        "installed_part": installed["part_code"] if installed else None,
        "decisions": evaluated,
        "counts": {status: counts[status] for status in ("compatible", "blocked", "needs_review")},
        "limit": limit,
        "minimum_confidence": required,
    }


def recall(db, data):
    review = _review(db, data)
    candidates = [
        fit for fit in review["decisions"]
        if fit["decision"] == "compatible" and policy.meets_confidence(fit, review["minimum_confidence"])
    ]
    limit = review["limit"]
    return {
        "model_code": review["model_code"],
        "matched_alias": review["matched_alias"],
        "category": review["category"],
        "installed_part": review["installed_part"],
        "counts": review["counts"],
        "candidate_count": len(candidates),
        "candidate_codes": [fit["part_code"] for fit in candidates[:limit]],
        "candidates": candidates[:limit],
        "truncated": len(candidates) > limit,
    }


def diagnose(db, data):
    review = _review(db, data)
    excluded = []
    for fit in review["decisions"]:
        omission = policy.confidence_exclusion(fit, review["minimum_confidence"])
        if omission is not None:
            excluded.append(omission)
    reasons = Counter(reason for fit in excluded for reason in fit["reasons"])
    limit = review["limit"]
    return {
        "model_code": review["model_code"],
        "category": review["category"],
        "counts": review["counts"],
        "reason_counts": dict(sorted(reasons.items())),
        "excluded_codes": [fit["part_code"] for fit in excluded[:limit]],
        "excluded": excluded[:limit],
        "truncated": len(excluded) > limit,
    }


def explain(db, data):
    printer = catalog.resolve_model(db, data.get("printer"))
    part = catalog.get_part(db, data.get("part_code"))
    installed = catalog.get_part(db, data["installed_part"]) if "installed_part" in data else None
    notes = records.applicable(db, printer, part["part_code"])
    decision = policy.explanation(printer, part, notes, installed)
    paths = substitution.walk(db, installed["part_code"], substitution.MAX_HOPS) if installed is not None else {}
    return {**decision, "route": paths.get(part["part_code"])}


def compare_models(db, data):
    labels = data.get("printers")
    if not isinstance(labels, list) or not 2 <= len(labels) <= 20:
        raise ValueError("printers must contain 2 to 20 model lookups.")
    part = catalog.get_part(db, data.get("part_code"))
    comparison = []
    observed = set()
    for label in labels:
        printer = catalog.resolve_model(db, label)
        if printer["model_code"] in observed:
            raise ValueError("Comparison cannot repeat one printer through multiple aliases.")
        observed.add(printer["model_code"])
        notes = records.applicable(db, printer, part["part_code"])
        comparison.append(policy.explanation(printer, part, notes))
    counts = Counter(row["decision"] for row in comparison)
    return {
        "part_code": part["part_code"],
        "comparison": comparison,
        "compatible_models": [row["printer"] for row in comparison if row["decision"] == "compatible"],
        "counts": {status: counts[status] for status in ("compatible", "blocked", "needs_review")},
    }


def required_interfaces(db, data):
    printer = catalog.resolve_model(db, data.get("printer"))
    category = catalog.choice(data.get("category"), "category", catalog.CATEGORIES)
    grouped = _group_notes(db, printer)
    by_interface = defaultdict(list)
    for part in catalog.matching_parts(db, category):
        fit = policy.assess(printer, part, grouped.get(part["part_code"], []))
        if fit["decision"] == "compatible":
            by_interface[part["interface"]].append(part["part_code"])
    return {
        "model_code": printer["model_code"],
        "category": category,
        "interfaces": [
            {"interface": interface, "compatible_parts": codes}
            for interface, codes in sorted(by_interface.items())
        ],
    }
