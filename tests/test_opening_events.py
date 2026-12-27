import copy
import json
from pathlib import Path

import pytest

from agency_delivery_orchestrator.common import ContractError
from agency_delivery_orchestrator.replay import initial_state, reduce_event, replay, summarize

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario():
    return json.loads((ROOT / "examples/clean-delivery.scenario.json").read_text())


def refuse(state, event, message):
    before = copy.deepcopy(state)
    with pytest.raises(ContractError, match=message):
        reduce_event(state, event)
    assert state == before


def test_opening_events_of_the_clean_example_replay(scenario):
    result = summarize(replay(scenario, scenario["events"][:4]))
    assert result["scope_approved"] is True
    assert result["task_status"] == {
        "t-caption": "complete",
        "t-video": "ready",
        "t-evergreen": "ready",
    }
    bindings = {row["deliverable_id"]: row for row in result["approval_bindings"]}
    assert bindings["d-caption"]["current_content_approval"] is True
    assert bindings["d-caption"]["current_dispatch_approval"] is True
    assert bindings["d-video"]["current_content_approval"] is False
    assert result["external_write_count"] == 0


def test_clean_example_still_stops_at_the_unsupported_dispatch(scenario):
    refuse(replay(scenario, scenario["events"][:4]), scenario["events"][4], "unsupported")


def test_completing_work_does_not_grant_approval(scenario):
    result = summarize(replay(scenario, scenario["events"][:2]))
    assert not any(
        row["current_content_approval"] or row["current_dispatch_approval"]
        for row in result["approval_bindings"]
    )


def test_content_approval_does_not_authorize_dispatch(scenario):
    result = summarize(replay(scenario, scenario["events"][:3]))
    caption = result["approval_bindings"][0]
    assert caption["current_content_approval"] is True
    assert caption["current_dispatch_approval"] is False


def test_later_source_change_invalidates_a_granted_approval(scenario):
    state = replay(scenario, scenario["events"][:4])
    change = copy.deepcopy(scenario["events"][0])
    change |= {
        "event_id": "e-change",
        "at": "2026-01-02T00:00:05Z",
        "kind": "source_revision_committed",
        "payload": {
            "request_id": "change",
            "fact_id": "battery-life",
            "expected_version": 1,
            "new_version": 2,
            "new_value": "Battery lasts 10 hours.",
        },
    }
    state = reduce_event(state, change)
    caption = summarize(state)["approval_bindings"][0]
    assert caption["current_content_approval"] is False
    assert caption["current_dispatch_approval"] is False
    late = copy.deepcopy(scenario["events"][2])
    late |= {"event_id": "e-late", "at": "2026-01-02T00:00:06Z"}
    late["payload"]["approval_id"] = "a-late"
    refuse(state, late, "does not match current")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"scope_version": 2}, "stale scope"),
        ({"approver_role": "client_approver"}, "does not match event actor"),
    ],
)
def test_brief_approval_must_match_scope_and_actor(scenario, change, message):
    event = scenario["events"][0]
    event["payload"] |= change
    refuse(initial_state(scenario), event, message)


def test_brief_needs_scope_authority_and_is_approved_once(scenario):
    repeat = copy.deepcopy(scenario["events"][0]) | {"event_id": "e-repeat"}
    refuse(reduce_event(initial_state(scenario), scenario["events"][0]), repeat, "already approved")
    roles = scenario["initial_campaign"]["authority_map"]
    next(row for row in roles if row["role"] == "account_owner")["allowed_approval_purposes"] = []
    refuse(initial_state(scenario), scenario["events"][0], "unauthorized approval role")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"task_id": "t-absent"}, "unknown task"),
        ({"deliverable_id": "d-video"}, "does not produce"),
        ({"deliverable_version": 2}, "stale deliverable"),
    ],
)
def test_completion_must_name_the_current_task_output(scenario, change, message):
    event = scenario["events"][1]
    event["payload"] |= change
    refuse(replay(scenario, scenario["events"][:1]), event, message)


def test_work_needs_approved_scope_and_is_completed_once(scenario):
    refuse(initial_state(scenario), scenario["events"][1], "scope is not approved")
    repeat = copy.deepcopy(scenario["events"][1]) | {"event_id": "e-repeat"}
    refuse(replay(scenario, scenario["events"][:2]), repeat, "already complete")


def test_work_waits_for_prerequisites(scenario):
    tasks = {row["task_id"]: row for row in scenario["initial_campaign"]["tasks"]}
    tasks["t-caption"]["depends_on"] = ["t-video"]
    state = replay(scenario, scenario["events"][:1])
    refuse(state, scenario["events"][1], "incomplete task prerequisites")
    video = copy.deepcopy(scenario["events"][7]) | {"at": "2026-01-02T00:00:02Z"}
    state = reduce_event(reduce_event(state, video), scenario["events"][1])
    assert summarize(state)["task_status"]["t-caption"] == "complete"


def test_work_can_only_be_completed_by_the_owning_role(scenario):
    roles = {row["role"]: row for row in scenario["initial_campaign"]["authority_map"]}
    roles["production_lead"]["allowed_event_kinds"].append("work_completed")
    event = scenario["events"][1] | {"actor_role": "production_lead"}
    refuse(replay(scenario, scenario["events"][:1]), event, "another role")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"approved_by_role": "account_owner"}, "does not match event actor"),
        ({"purpose": "scope"}, "unauthorized approval role"),
        ({"subject_id": "d-absent"}, "unknown deliverable"),
        ({"subject_version": 2}, "does not match current"),
        ({"fact_refs": []}, "does not match current"),
        ({"valid": False}, "does not match current"),
        ({"approved_at": "2026-01-02T00:00:04Z"}, "dated after"),
    ],
)
def test_approval_must_be_authorized_current_and_complete(scenario, change, message):
    event = scenario["events"][2]
    event["payload"] |= change
    refuse(replay(scenario, scenario["events"][:2]), event, message)


def test_approval_id_cannot_be_reused(scenario):
    state = replay(scenario, scenario["events"][:3])
    event = scenario["events"][3]
    event["payload"]["approval_id"] = "a-content-caption"
    refuse(state, event, "already used")


def test_existing_approval_does_not_hide_a_bad_one(scenario):
    state = replay(scenario, scenario["events"][:3])
    event = copy.deepcopy(scenario["events"][2]) | {"event_id": "e-second"}
    event["payload"] |= {"approval_id": "a-second", "subject_version": 9}
    refuse(state, event, "does not match current")


def test_approvals_without_replay_support_are_rejected(scenario):
    roles = {row["role"]: row for row in scenario["initial_campaign"]["authority_map"]}
    roles["client_approver"]["allowed_approval_purposes"].append("commercial")
    event = scenario["events"][2]
    event["payload"]["purpose"] = "commercial"
    refuse(replay(scenario, scenario["events"][:2]), event, "unsupported approval purpose")


def test_restart_between_opening_events_gives_the_same_state(scenario):
    events = scenario["events"][:4]
    full = replay(scenario, events)
    for stop in range(1, 4):
        state = json.loads(json.dumps(replay(scenario, events[:stop])))
        for event in events[stop:]:
            state = reduce_event(state, event)
        assert state == full
