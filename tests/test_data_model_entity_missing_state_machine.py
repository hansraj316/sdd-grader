"""Tests for DATA-MODEL-ENTITY-MISSING-STATE-MACHINE pitfall.

Fires when a data-model entity has a status/state column but its full text
contains no valid-transition or FSM documentation vocabulary.

Sources: Kiro Business Logic gate; DDD Aggregate Invariants; Canon Volere §13.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _data_model_entity_missing_state_machine
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "DATA-MODEL-ENTITY-MISSING-STATE-MACHINE"


def _dm(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="data-model.md",
        type=ArtifactType.DATA_MODEL,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _ids(art: Artifact) -> list[str]:
    return [f.pitfall_id for f in _data_model_entity_missing_state_machine(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases — entity has status/state column but no transition docs
# ---------------------------------------------------------------------------


def test_fires_status_column_no_transitions():
    """Entity has 'status' column with no state machine documentation."""
    art = _dm("""
        # Data Model

        ## Entities

        ### Order

        | Field      | Type      | Notes            |
        |------------|-----------|------------------|
        | id         | UUID      | Primary key      |
        | user_id    | UUID      | FK → User        |
        | status     | varchar   | Order status     |
        | created_at | timestamp | Audit            |
    """)
    assert PITFALL in _ids(art)


def test_fires_state_column_no_fsm_docs():
    """Entity has 'state' column with no FSM documentation."""
    art = _dm("""
        # Data Model

        ### Payment

        | Field          | Type    | Notes          |
        |----------------|---------|----------------|
        | id             | UUID    | PK             |
        | amount         | decimal | Charge amount  |
        | state          | enum    | Payment state  |
        | created_at     | timestamp | Audit       |
    """)
    assert PITFALL in _ids(art)


def test_fires_workflow_state_column():
    """Entity has 'workflow_state' column but no transition table."""
    art = _dm("""
        # Data Model

        ### Task

        | Field          | Type    | Notes              |
        |----------------|---------|---------------------|
        | id             | UUID    | PK                 |
        | title          | varchar | Task title         |
        | workflow_state | varchar | Current workflow   |
        | assignee_id    | UUID    | FK → User          |
    """)
    assert PITFALL in _ids(art)


def test_fires_approval_status_column():
    """Entity has 'approval_status' column but no allowed transitions documented."""
    art = _dm("""
        # Data Model

        ### Document

        | Field           | Type    | Notes                 |
        |-----------------|---------|----------------------|
        | id              | UUID    | PK                   |
        | title           | varchar | Document title       |
        | approval_status | varchar | draft/pending/approved|
        | author_id       | UUID    | FK → User            |
    """)
    assert PITFALL in _ids(art)


def test_fires_payment_status_column():
    """Entity has 'payment_status' column with no state machine docs."""
    art = _dm("""
        # Data Model

        ### Invoice

        | Field          | Type    | Notes              |
        |----------------|---------|---------------------|
        | id             | UUID    | PK                 |
        | amount         | decimal | Invoice total      |
        | payment_status | varchar | unpaid/paid/failed |
        | due_date       | date    | Payment deadline   |
    """)
    assert PITFALL in _ids(art)


def test_fires_booking_status_column():
    """Entity has 'booking_status' column with no transition documentation."""
    art = _dm("""
        # Data Model

        ### Booking

        | Field          | Type    | Notes              |
        |----------------|---------|---------------------|
        | id             | UUID    | PK                 |
        | user_id        | UUID    | FK → User          |
        | booking_status | varchar | pending/confirmed  |
        | event_date     | date    | Event date         |
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Silent cases — transitions or FSM docs are present, or no status column
# ---------------------------------------------------------------------------


def test_silent_state_machine_keyword():
    """Entity has 'status' but document mentions 'state machine'."""
    art = _dm("""
        # Data Model

        ### Order

        | Field      | Type    | Notes        |
        |------------|---------|--------------|
        | id         | UUID    | PK           |
        | status     | enum    | Order status |

        The Order entity uses a state machine: pending → processing → shipped → delivered.
    """)
    assert PITFALL not in _ids(art)


def test_silent_valid_transition_keyword():
    """Entity mentions 'valid transition' in its body."""
    art = _dm("""
        # Data Model

        ### Payment

        | Field  | Type    | Notes          |
        |--------|---------|----------------|
        | id     | UUID    | PK             |
        | state  | enum    | Payment state  |

        Valid transitions: created → pending → completed | failed.
    """)
    assert PITFALL not in _ids(art)


def test_silent_fsm_keyword():
    """Entity contains 'FSM' acronym."""
    art = _dm("""
        # Data Model

        ### Subscription

        | Field  | Type    | Notes             |
        |--------|---------|------------------|
        | id     | UUID    | PK               |
        | status | varchar | Subscription status|

        FSM: active → paused → cancelled; active → cancelled.
    """)
    assert PITFALL not in _ids(art)


def test_silent_state_diagram_keyword():
    """Entity mentions 'state diagram'."""
    art = _dm("""
        # Data Model

        ### Ticket

        | Field  | Type    | Notes         |
        |--------|---------|---------------|
        | id     | UUID    | PK            |
        | status | varchar | Ticket status |

        See state diagram in architecture docs for allowed status progressions.
    """)
    assert PITFALL not in _ids(art)


def test_silent_status_flow_keyword():
    """Entity mentions 'status flow'."""
    art = _dm("""
        # Data Model

        ### Order

        | Field  | Type    | Notes        |
        |--------|---------|--------------|
        | id     | UUID    | PK           |
        | status | varchar | Order status |

        Status flow: pending → confirmed → shipped → delivered.
    """)
    assert PITFALL not in _ids(art)


def test_silent_allowed_values_keyword():
    """Entity mentions 'allowed values' for the status field."""
    art = _dm("""
        # Data Model

        ### Task

        | Field  | Type    | Notes          |
        |--------|---------|----------------|
        | id     | UUID    | PK             |
        | status | varchar | Workflow status |

        Allowed values: todo, in-progress, done, cancelled.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_status_column():
    """Entity has no status/state column — should not fire."""
    art = _dm("""
        # Data Model

        ### Product

        | Field       | Type    | Notes          |
        |-------------|---------|----------------|
        | id          | UUID    | PK             |
        | name        | varchar | Product name   |
        | price       | decimal | Unit price     |
        | category_id | UUID    | FK → Category  |
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_data_model_artifact():
    """Non-data-model artifact must never fire."""
    raw = textwrap.dedent("""
        # Plan

        Deploy the service. The order status column will be updated.
        No state machine documentation needed in this artifact.
    """).strip()
    art = Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_transition_from_keyword():
    """Entity mentions 'transition from'."""
    art = _dm("""
        # Data Model

        ### Claim

        | Field        | Type    | Notes        |
        |--------------|---------|--------------|
        | id           | UUID    | PK           |
        | claim_status | varchar | Claim status |

        Transition from submitted to under_review requires a reviewer assignment.
    """)
    assert PITFALL not in _ids(art)


def test_silent_allowed_transition_keyword():
    """Entity mentions 'allowed transition'."""
    art = _dm("""
        # Data Model

        ### Request

        | Field          | Type    | Notes          |
        |----------------|---------|----------------|
        | id             | UUID    | PK             |
        | request_status | varchar | Request status |

        Allowed transitions: open → in_progress → resolved | closed.
    """)
    assert PITFALL not in _ids(art)
