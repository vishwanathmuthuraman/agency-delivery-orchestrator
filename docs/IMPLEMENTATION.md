# Initial implementation — 0.1.0

This is the first implemented offline slice. “Complete” below means the bounded component passed the recorded checks; it does not mean the proposed product or evaluation is complete.

## Completed component tasks

| Task | Work | Status | Delivered behavior |
|---|---|---|---|
| C01 | Validate campaign contracts and task dependencies | Complete for this slice | Tenant/campaign and role checks, stable topological order, cycle rejection, source references and recomputed minute/rate costs. |
| C02 | Inspect readiness and current approvals | Complete for this slice | Prerequisite-aware initial readiness, exact budget totals and approvals bound to content revision, source versions, purpose and authorized role. |
| C03 | Package, test and document the slice | Complete for this slice | Independent Python package, packaged existing schema resources, locked dependencies, CLI error behavior, behavioral tests, CI and captured demo evidence. |

Source: [core](../src/agency_delivery_orchestrator/core.py), [contracts/utilities](../src/agency_delivery_orchestrator/common.py), [CLI](../src/agency_delivery_orchestrator/cli.py), [behavioral tests](../tests/test_core.py), [CLI tests](../tests/test_cli.py). Runtime selection is recorded in [ADR 0001](decisions/0001-offline-core.md).

## What actually ran

Verified on Python **3.12.13**, Darwin: **24 tests passed, zero failed**, Ruff lint/format checks passed. A wheel was built, installed with locked dependency hashes into a fresh environment and exercised from outside the checkout; its schema files loaded from the installed package. The CLI input/output hashes and implementation-file hashes are in the [verification record](../reports/initial-implementation/verification.json). That file identifies exact tested inputs; expected specifications were not copied into an execution report.

```sh
uv sync --locked
uv run --locked agency inspect examples/duplicate-dispatch.scenario.json
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
uv run --locked pytest
```

Observed demo: The inspector reports the initial campaign cost, prerequisite readiness and content/dispatch approval bindings. Changing a referenced fact invalidates its binding while unrelated content retains its approval. Events are not replayed and external writes remain zero.

[Captured output](../reports/initial-implementation/demo-1.json). Test use of authored expected files is restricted to development assertions; application code does not open them. These are component regressions, not independent held-out evaluation or performance measurements.

## Event reduction slice (M1/M2, one event type)

Source: [reducer](../src/agency_delivery_orchestrator/replay.py), [tests](../tests/test_replay.py).

Implemented: an in-memory pure reducer and replay from the validated initial state for `source_revision_committed` only. It checks the event schema, tenant/campaign match, role authority, duplicate event identity, chronological order, expected-version match and a version increment of exactly one. Each applied event extends a SHA-256 history digest; input states and events are not mutated. Revising a fact invalidates only approvals bound to the old fact version, using the existing approval binding check. Replay from the start and resume from a JSON round-tripped intermediate state produce identical results.

Commands run: `uv run --locked ruff check src tests`, `uv run --locked ruff format --check src tests`, `uv run --locked pytest`, `python scripts/check_public_docs.py`. Observed: Ruff passed, 35 tests passed (11 new in `tests/test_replay.py`, none failed) and `scripts/check_public_docs.py` completed without error.

Limits recorded with that revision: all other event kinds were rejected as unsupported, so the bundled scenarios are not fully replayed. No durable storage, file persistence or CLI command exists; "restart" is tested only as state serialization. Cost deltas, commercial decisions, artifact revisions and external actions are not implemented. Not exposed through `inspect`, which still reports `events_replayed: false`.

## Opening events (M1/M2) — 26 December 2026

Source: [reducer](../src/agency_delivery_orchestrator/replay.py), [tests](../tests/test_opening_events.py).

Added `brief_approved`, `work_completed` and `approval_granted` (content and dispatch purposes). A brief must match the current scope version and is approved once. Work needs an approved scope, the owning role, the current deliverable version and completed prerequisites. An approval must come from the acting role and match the deliverable's current version and evidence. Completing work never grants approval, and content approval never authorizes dispatch. A refused event leaves the state unchanged.

Commands run on Python 3.12.13, Darwin: `uv run --locked ruff format src tests`, `ruff check src tests`, `pytest -q --cov`, `scripts/check_public_docs.py`, and the test suite against a freshly installed wheel. Observed: **60 tests passed** (35 earlier plus 25 in `tests/test_opening_events.py`) with 93.72% branch-aware coverage. The first four events of `clean-delivery` replay; the fifth, a dispatch request, is rejected as unsupported.

Limits at that date: four of fourteen event kinds were supported (five after the client change section below), and no bundled scenario replays to its end. Scope and commercial approvals through `approval_granted`, deliverable status transitions, dispatch and durable storage are not implemented. An approval can be recorded before the brief is approved or the work is finished. Dispatch must check both before it is added. Replay is not exposed in the CLI.

## Client change intake (M3) — 29 December 2026

Source: [reducer](../src/agency_delivery_orchestrator/replay.py), [tests](../tests/test_client_change.py).

Added `client_change_received`. It records a change request (request ID, fact, base fact version, proposed value, time, status `received`) after checking the actor role, that the fact exists, that the base version is current and that the request ID is new. It does not alter the fact, costs or approvals; a later reviewed revision must do that. `summarize` now lists `change_requests`.

Commands run: `uv run --locked ruff check src tests`, `uv run --locked ruff format --check src tests`, `pytest -q`, `python scripts/check_public_docs.py`. Observed: **68 tests passed** (60 earlier plus 8 in `tests/test_client_change.py`) and the documentation check passed. The first event of `client-claim-change` replays; the second, `impact_reviewed`, is rejected as unsupported.

Still missing: impact review, commercial decisions, artifact revision, dispatch and later kinds; five of fourteen event kinds are supported. Overlapping open requests for one fact are not yet reconciled. No durable storage or CLI replay exists.

## Relationship to the full plan

M1–M3 have limited component evidence, including partial event replay. There is no operational coordination loop or completed milestone. M4 and M5 remain pending.

The [build plan](03-build-plan.md), [requirements](01-product-requirements.md), [evaluation](04-evaluation.md) and [definition of done](05-definition-of-done.md) remain the release criteria. Planned acceptance registers describe the wider system; partial progress does not replace their full conditions. Documentation checks validate authored artifacts separately from application CI.

## Explicit limits

This is an initial-state inspector. It does not process client changes, assign capacity, chase people, send reminders, reserve outbox actions, dispatch content, reconcile receipts or complete campaigns. The six lifecycle examples validate as inputs; their full expected outcomes have not been executed.

All example records and observations are synthetic. No network integration or external business action exists in this slice. Financial and property results support human review. No customer impact, trained-model quality, production readiness or independent endorsement is established.

## Next implementation steps

1. Persist campaign/event history and extend the reducer (five kinds exist; see above); replay missing-input, client-change and capacity cases with exact cost deltas.
2. Implement version-bound commercial/content decisions, role checks and immutable handoff history.
3. Add durable action reservations and mock outcome reconciliation; test duplicate dispatch, uncertain delivery and acceptance/billing separation before any live connector.

For each step, add meaningful failure-case tests, capture actual output, preserve evidence/time/money boundaries, and update this record with the revision and unresolved limitations. Do not mark the full release complete from component test counts.
