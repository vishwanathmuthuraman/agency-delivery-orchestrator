"""Deterministic event reduction for the kinds in HANDLERS; every other kind is rejected."""

import copy

from .common import ContractError, digest, timestamp, validate_shape
from .core import current_approval, validate_scenario


def _find(rows, key, identity, message):
    row = next((row for row in rows if row[key] == identity), None)
    if row is None:
        raise ContractError(message)
    return row


def _require_actor(event, claimed_role):
    if claimed_role != event["actor_role"]:
        raise ContractError("payload role does not match event actor")


def _brief_approved(campaign, event, role):
    payload = event["payload"]
    _require_actor(event, payload["approver_role"])
    if "scope" not in role["allowed_approval_purposes"]:
        raise ContractError("unauthorized approval role")
    if payload["scope_version"] != campaign["scope_version"]:
        raise ContractError("stale scope version")
    if campaign["scope_approved"]:
        raise ContractError("scope already approved")
    campaign["scope_approved"] = True


def _work_completed(campaign, event, role):
    payload = event["payload"]
    if not campaign["scope_approved"]:
        raise ContractError("scope is not approved")
    task = _find(campaign["tasks"], "task_id", payload["task_id"], "unknown task")
    if task["owner_role"] != event["actor_role"]:
        raise ContractError("task belongs to another role")
    if task["deliverable_id"] != payload["deliverable_id"]:
        raise ContractError("task does not produce this deliverable")
    deliverable = _find(
        campaign["deliverables"], "deliverable_id", task["deliverable_id"], "unknown deliverable"
    )
    if deliverable["version"] != payload["deliverable_version"]:
        raise ContractError("stale deliverable version")
    if task["status"] == "complete":
        raise ContractError("task already complete")
    status = {row["task_id"]: row["status"] for row in campaign["tasks"]}
    if any(status[parent] != "complete" for parent in task["depends_on"]):
        raise ContractError("incomplete task prerequisites")
    task["status"] = "complete"


def _approval_granted(campaign, event, role):
    payload = event["payload"]
    _require_actor(event, payload["approved_by_role"])
    if payload["purpose"] not in role["allowed_approval_purposes"]:
        raise ContractError("unauthorized approval role")
    if payload["purpose"] not in {"content", "dispatch"}:
        raise ContractError("unsupported approval purpose")
    if any(row["approval_id"] == payload["approval_id"] for row in campaign["approvals"]):
        raise ContractError("approval ID already used")
    if timestamp(payload["approved_at"]) > timestamp(event["at"]):
        raise ContractError("approval is dated after its event")
    deliverable = _find(
        campaign["deliverables"], "deliverable_id", payload["subject_id"], "unknown deliverable"
    )
    # Judge the new approval alone, so an older valid one cannot hide a bad binding.
    alone = campaign | {"approvals": [payload]}
    if not current_approval(alone, deliverable, payload["purpose"], event["at"]):
        raise ContractError("approval does not match current content and evidence")
    campaign["approvals"].append(copy.deepcopy(payload))


def _source_revision_committed(campaign, event, role):
    payload = event["payload"]
    fact = _find(campaign["source_facts"], "fact_id", payload["fact_id"], "unknown source fact")
    if fact["version"] != payload["expected_version"]:
        raise ContractError("stale source revision")
    if payload["new_version"] != fact["version"] + 1:
        raise ContractError("source revision must advance by one")
    fact["version"] = payload["new_version"]
    fact["value"] = payload["new_value"]


def _client_change_received(campaign, event, role):
    """Record a change request only; facts, costs and approvals stay untouched."""
    payload = event["payload"]
    fact = _find(campaign["source_facts"], "fact_id", payload["fact_id"], "unknown source fact")
    if fact["version"] != payload["expected_fact_version"]:
        raise ContractError("stale fact version")
    requests = campaign.setdefault("change_requests", [])
    if any(row["request_id"] == payload["request_id"] for row in requests):
        raise ContractError("change request ID already used")
    requests.append(
        {
            "request_id": payload["request_id"],
            "fact_id": payload["fact_id"],
            "base_fact_version": payload["expected_fact_version"],
            "proposed_value": payload["new_value"],
            "received_at": event["at"],
            "status": "received",
        }
    )


HANDLERS = {
    "client_change_received": _client_change_received,
    "brief_approved": _brief_approved,
    "work_completed": _work_completed,
    "approval_granted": _approval_granted,
    "source_revision_committed": _source_revision_committed,
}
SUPPORTED_KINDS = frozenset(HANDLERS)


def initial_state(scenario):
    campaign = validate_scenario(scenario)
    return {
        "campaign": copy.deepcopy(campaign),
        "applied_event_ids": [],
        "last_event_at": None,
        "history_digest": digest({"tenant_id": campaign["tenant_id"], "genesis": True}),
    }


def reduce_event(state, event):
    """Return a new state; the input state and event are never mutated."""
    validate_shape(event, "event")
    campaign = state["campaign"]
    if (event["tenant_id"], event["campaign_id"]) != (
        campaign["tenant_id"],
        campaign["campaign_id"],
    ):
        raise ContractError("tenant or campaign mismatch")
    roles = {row["role"]: row for row in campaign["authority_map"]}
    role = roles.get(event["actor_role"])
    if role is None or event["kind"] not in role["allowed_event_kinds"]:
        raise ContractError("unauthorized event role")
    if event["kind"] not in SUPPORTED_KINDS:
        raise ContractError("unsupported event kind")
    if event["event_id"] in state["applied_event_ids"]:
        raise ContractError("event already applied")
    at = timestamp(event["at"])
    if state["last_event_at"] is not None and at < timestamp(state["last_event_at"]):
        raise ContractError("events must be chronologically ordered")

    result = copy.deepcopy(state)
    HANDLERS[event["kind"]](result["campaign"], event, role)
    result["applied_event_ids"].append(event["event_id"])
    result["last_event_at"] = event["at"]
    result["history_digest"] = digest({"previous": state["history_digest"], "event": event})
    return result


def replay(scenario, events=None):
    """Replay events (default: the scenario's own) from the initial state."""
    state = initial_state(scenario)
    for event in scenario["events"] if events is None else events:
        state = reduce_event(state, event)
    return state


def summarize(state):
    campaign = state["campaign"]
    at = state["last_event_at"] or "1970-01-01T00:00:00Z"
    return {
        "scope_approved": campaign["scope_approved"],
        "task_status": {row["task_id"]: row["status"] for row in campaign["tasks"]},
        "fact_versions": {row["fact_id"]: row["version"] for row in campaign["source_facts"]},
        "approval_bindings": [
            {
                "deliverable_id": row["deliverable_id"],
                "current_content_approval": current_approval(campaign, row, "content", at),
                "current_dispatch_approval": current_approval(campaign, row, "dispatch", at),
            }
            for row in campaign["deliverables"]
        ],
        "change_requests": copy.deepcopy(campaign.get("change_requests", [])),
        "applied_event_ids": list(state["applied_event_ids"]),
        "history_digest": state["history_digest"],
        "external_write_count": 0,
    }
