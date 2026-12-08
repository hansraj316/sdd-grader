"""Tests for PLAN-MISSING-IDEMPOTENCY-STRATEGY pitfall check.

Fires when a deployment plan contains write-operation vocabulary (POST endpoints,
message consumers, payment processing, etc.) but has no idempotency strategy.

Sources: Kiro production-readiness (Data Integrity); Stripe/AWS best practices;
ISO 25010 §8.4.3 Fault Tolerance.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _plan_missing_idempotency_strategy
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "PLAN-MISSING-IDEMPOTENCY-STRATEGY"


def _plan(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="plan.md",
        type=ArtifactType.PLAN,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _spec(raw: str) -> Artifact:
    raw = textwrap.dedent(raw).strip()
    return Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )


def _ids(art: Artifact) -> list[str]:
    return [f.pitfall_id for f in _plan_missing_idempotency_strategy(art, CATALOG)]


# ---------------------------------------------------------------------------
# FIRE cases — write-operation vocab with no idempotency strategy
# ---------------------------------------------------------------------------

def test_fire_post_endpoint():
    """POST endpoint in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - The API exposes POST /orders to create new orders.
        - Orders are stored in PostgreSQL.
    """)
    assert PITFALL in _ids(art)


def test_fire_message_consumer():
    """Message consumer in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - A message consumer reads from the payments SQS queue and processes each payment.
        - Failed messages are retried up to 3 times.
    """)
    assert PITFALL in _ids(art)


def test_fire_payment_processing():
    """Payment processing in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - The checkout service handles payment processing via Stripe.
        - Payments are charged to the customer credit card.
    """)
    assert PITFALL in _ids(art)


def test_fire_queue_worker():
    """Queue worker in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - A queue worker consumes email notification events from RabbitMQ.
        - Each email is sent via SendGrid.
    """)
    assert PITFALL in _ids(art)


def test_fire_event_handler():
    """Event handler in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - An event handler processes order-created events from the event bus.
        - The handler writes order details to the reporting database.
    """)
    assert PITFALL in _ids(art)


def test_fire_insert_into():
    """INSERT INTO in plan with no idempotency strategy fires."""
    art = _plan("""
        ## Deployment

        - The service inserts new user records into the users table on registration.
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# SILENT cases — idempotency strategy present silences the check
# ---------------------------------------------------------------------------

def test_silent_idempotency_key():
    """Explicit idempotency key strategy → silent."""
    art = _plan("""
        ## Deployment

        - POST /orders creates new orders with an idempotency key in the X-Idempotency-Key header.
        - Duplicate requests with the same key return the original response.
    """)
    assert PITFALL not in _ids(art)


def test_silent_deduplication():
    """Deduplication strategy → silent."""
    art = _plan("""
        ## Deployment

        - A message consumer reads from the payments SQS queue.
        - SQS FIFO queue deduplication is enabled to prevent duplicate processing.
    """)
    assert PITFALL not in _ids(art)


def test_silent_exactly_once():
    """Exactly-once semantics → silent."""
    art = _plan("""
        ## Deployment

        - The queue worker processes events with exactly-once Kafka producer semantics.
    """)
    assert PITFALL not in _ids(art)


def test_silent_upsert():
    """UPSERT strategy → silent."""
    art = _plan("""
        ## Deployment

        - The service uses UPSERT to insert new records, preventing duplicate rows on retry.
    """)
    assert PITFALL not in _ids(art)


def test_silent_on_conflict():
    """ON CONFLICT clause → silent."""
    art = _plan("""
        ## Deployment

        - POST /registrations inserts into the users table using ON CONFLICT DO NOTHING.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_deploy_vocab():
    """Plan with write vocab but no deployment vocabulary → silent (guard fails)."""
    art = _plan("""
        ## Overview

        - The API will expose POST /orders.
        - Insert new records for each order.
    """)
    assert PITFALL not in _ids(art)


def test_silent_in_fenced_block():
    """Write vocab inside a fenced code block → silent."""
    art = _plan("""
        ## Deployment

        The service deploys to Kubernetes.

        ```
        POST /orders - create a new order (insert into orders table)
        ```
    """)
    assert PITFALL not in _ids(art)


def test_silent_heading_line():
    """Write vocab only on a heading line → silent."""
    art = _plan("""
        ## Deployment

        The service is deployed to AWS.

        ### POST /orders Handler
    """)
    assert PITFALL not in _ids(art)


def test_silent_spec_artifact():
    """Spec artifact → check does not apply."""
    art = _spec("The system shall expose POST /orders to create new orders.")
    assert PITFALL not in _ids(art)


def test_silent_idempotent_keyword():
    """'idempotent' anywhere in document → silent."""
    art = _plan("""
        ## Deployment

        - POST /orders creates new orders.
        - All write operations are idempotent via unique constraint enforcement.
    """)
    assert PITFALL not in _ids(art)


def test_silent_request_id_with_deduplication():
    """request-id paired with deduplication keyword → silent (deduplication word silences it)."""
    art = _plan("""
        ## Deployment

        - The payment service processes payments via Stripe.
        - Each payment includes a unique request-id for deduplication.
    """)
    assert PITFALL not in _ids(art)


def test_fire_request_id_tracing_only():
    """request-id used only for tracing/logging → still fires (request-id alone is NOT idempotency)."""
    art = _plan("""
        ## Deployment

        - The service deploys to Kubernetes.
        - POST /orders creates new orders, stored in PostgreSQL.
        - Generate a fresh request-id for every HTTP attempt and log it for tracing.
    """)
    assert PITFALL in _ids(art)


def test_silent_unique_constraint():
    """unique constraint strategy → silent."""
    art = _plan("""
        ## Deployment

        - POST /orders inserts a new order row.
        - A unique constraint on the client_operation_key column prevents duplicate rows on retry.
    """)
    assert PITFALL not in _ids(art)


def test_silent_conditional_write():
    """conditional write strategy → silent."""
    art = _plan("""
        ## Deployment

        - POST /orders creates new orders via a conditional write that checks for existing order ID.
    """)
    assert PITFALL not in _ids(art)
