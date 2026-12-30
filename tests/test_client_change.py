import copy
import json
from pathlib import Path

import pytest

from agency_delivery_orchestrator.common import ContractError
from agency_delivery_orchestrator.replay import initial_state, reduce_event, replay, summarize

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario():
    return json.loads((ROOT / "examples/client-claim-change.scenario.json").read_text())


def test_change_is_recorded_without_changing_the_fact(scenario):
    state = replay(scenario, scenario["events"][:1])
    result = summarize(state)
    assert result["change_requests"] == [
        {
            "request_id": "change-1",
            "fact_id": "battery-life",
            "base_fact_version": 1,
            "proposed_value": "Battery lasts 10 hours.",
            "received_at": "2026-01-02T00:00:01Z",
            "status": "received",
        }
    ]
    assert result["fact_versions"]["battery-life"] == 1
    assert result["external_write_count"] == 0


def test_change_does_not_invalidate_approvals(scenario):
    # Summaries are judged at the last event time, so compare the stored approvals instead.
    before = initial_state(scenario)["campaign"]["approvals"]
    after = replay(scenario, scenario["events"][:1])["campaign"]["approvals"]
    assert before == after
    assert after


def test_input_state_is_not_mutated(scenario):
    state = initial_state(scenario)
    before = copy.deepcopy(state)
    reduce_event(state, scenario["events"][0])
    assert state == before


def test_stale_fact_version_is_refused(scenario):
    event = copy.deepcopy(scenario["events"][0])
    event["payload"]["expected_fact_version"] = 2
    with pytest.raises(ContractError, match="stale fact version"):
        reduce_event(initial_state(scenario), event)


def test_unknown_fact_is_refused(scenario):
    event = copy.deepcopy(scenario["events"][0])
    event["payload"]["fact_id"] = "missing"
    with pytest.raises(ContractError, match="unknown source fact"):
        reduce_event(initial_state(scenario), event)


def test_reused_request_id_is_refused(scenario):
    state = replay(scenario, scenario["events"][:1])
    event = copy.deepcopy(scenario["events"][0])
    event["event_id"] = "e-again"
    event["at"] = "2026-01-02T00:00:09Z"
    with pytest.raises(ContractError, match="request ID already used"):
        reduce_event(state, event)


def test_wrong_role_is_refused(scenario):
    event = copy.deepcopy(scenario["events"][0])
    event["actor_role"] = "connector"
    with pytest.raises(ContractError, match="unauthorized event role"):
        reduce_event(initial_state(scenario), event)


def test_next_event_is_still_unsupported(scenario):
    state = replay(scenario, scenario["events"][:1])
    with pytest.raises(ContractError, match="unsupported"):
        reduce_event(state, scenario["events"][1])
