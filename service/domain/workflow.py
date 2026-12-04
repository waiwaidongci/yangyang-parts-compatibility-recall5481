"""Expose catalog maintenance, fitment evidence, substitute recall, and ranking trials."""
from . import catalog, experiment, records, retrieval, substitution


def configure(db):
    catalog.configure(db)
    records.configure(db)
    substitution.configure(db)
    experiment.configure(db)


def _fields(data, required, optional=()):
    missing = sorted(set(required) - set(data))
    if missing:
        raise ValueError(f"Missing fields: {', '.join(missing)}.")
    unknown = sorted(set(data) - set(required) - set(optional))
    if unknown:
        raise ValueError(f"Unknown fields: {', '.join(unknown)}.")


def register_printer(db, data):
    _fields(data, ("model_code", "series", "region", "generation"), ("aliases",))
    return catalog.register_model(db, data)


def resolve_printer(db, data):
    _fields(data, ("printer",))
    return catalog.resolve_model(db, data["printer"])


def register_part(db, data):
    _fields(data, ("part_code", "category", "interface"), ("region", "status"))
    return catalog.register_part(db, data)


def part_details(db, data):
    _fields(data, ("part_code",))
    return catalog.get_part(db, data["part_code"])


def update_part_status(db, data):
    _fields(data, ("part_code", "status", "expected_revision"))
    return catalog.set_status(db, data["part_code"], data["expected_revision"], data["status"])


def record_fitment(db, data):
    _fields(data, ("note_id", "part_code", "scope", "target", "source", "reference", "outcome", "explanation",
                   "expected_revision"), ("minimum_generation", "maximum_generation"))
    return records.write(db, data)


def fitment_history(db, data):
    _fields(data, ("note_id",), ("after_revision", "limit"))
    return records.history(db, data["note_id"], data.get("after_revision", 0), data.get("limit", 25))


def evidence_coverage(db, data):
    _fields(data, ("part_code",))
    return records.coverage(db, data)


def affected_printers(db, data):
    _fields(data, ("note_id",))
    return records.affected_models(db, data["note_id"])


def add_supersession(db, data):
    _fields(data, ("route_id", "prior_part", "next_part", "bulletin"))
    return substitution.link(db, data)


def update_supersession(db, data):
    _fields(data, ("route_id", "active", "expected_revision"))
    return substitution.set_active(db, data["route_id"], data["active"], data["expected_revision"])


def supersession_paths(db, data):
    _fields(data, ("prior_part",), ("max_hops",))
    return substitution.trace(db, data["prior_part"], data.get("max_hops", 2))


def terminal_supersessions(db, data):
    _fields(data, ("prior_part",), ("max_hops",))
    return substitution.terminal_routes(db, data["prior_part"], data.get("max_hops", 2))


def prior_parts(db, data):
    _fields(data, ("part_code",), ("include_inactive",))
    return substitution.inbound(db, data["part_code"], data.get("include_inactive", False))


def _search_input(data):
    _fields(data, ("printer",), ("category", "installed_part", "limit", "route_only", "max_hops", "minimum_confidence"))


def recall_parts(db, data):
    _search_input(data)
    return retrieval.recall(db, data)


def inspect_exclusions(db, data):
    _search_input(data)
    return retrieval.diagnose(db, data)


def explain_fitment(db, data):
    _fields(data, ("printer", "part_code"), ("installed_part",))
    return retrieval.explain(db, data)


def compatible_interfaces(db, data):
    _fields(data, ("printer", "category"))
    return retrieval.required_interfaces(db, data)


def compare_printers(db, data):
    _fields(data, ("printers", "part_code"))
    return retrieval.compare_models(db, data)


def open_experiment(db, data):
    _fields(data, ("experiment_id", "printer", "installed_part"),
            ("category", "limit", "max_hops", "minimum_confidence", "page_size"))
    return experiment.create(db, data)


def fetch_experiment_page(db, data):
    _fields(data, ("experiment_id", "page_index"))
    return experiment.fetch_page(db, data)


def confirm_selection(db, data):
    _fields(data, ("experiment_id", "part_code"), ("repair_ref",))
    return experiment.confirm(db, data)


def experiment_results(db, data):
    _fields(data, ("experiment_id",))
    return experiment.results(db, data)


ACTIONS = {action.__name__: action for action in (
    register_printer, resolve_printer, register_part, part_details, update_part_status, record_fitment, fitment_history,
    evidence_coverage, affected_printers, add_supersession, update_supersession, supersession_paths,
    terminal_supersessions, prior_parts, recall_parts,
    inspect_exclusions, explain_fitment, compatible_interfaces, compare_printers,
    open_experiment, fetch_experiment_page, confirm_selection, experiment_results,
)}

# Writes that allocate positions or record outcomes honor Idempotency-Key receipts.
# Reads such as experiment_results stay volatile and always see current state.
REPLAY_ACTIONS = frozenset({"open_experiment", "fetch_experiment_page", "confirm_selection"})
