"""Tests for DATA-MODEL-MISSING-INDEXES pitfall.

Fires when a data-model entity has query-critical fields in its attribute table
(email, slug, username, phone, status, created_at, updated_at) but no index
declaration in its entity full text.

Sources: PostgreSQL indexing best practices; Kiro data-model production-readiness;
ISO/IEC 25010 §8.3.2 Time Behaviour.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _data_model_missing_indexes
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "DATA-MODEL-MISSING-INDEXES"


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
    return [f.pitfall_id for f in _data_model_missing_indexes(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases — entity has query-critical field but no index declaration
# ---------------------------------------------------------------------------


def test_fires_email_no_index():
    """Entity has 'email' column with no index declaration."""
    art = _dm("""
        # Data Model

        ### User

        | Field      | Type      | Notes            |
        |------------|-----------|------------------|
        | id         | UUID      | Primary key      |
        | email      | varchar   | User email       |
        | name       | varchar   | Full name        |
        | created_at | timestamp | Audit            |
    """)
    assert PITFALL in _ids(art)


def test_fires_slug_no_index():
    """Entity has 'slug' column with no index declaration."""
    art = _dm("""
        # Data Model

        ### Post

        | Field      | Type    | Notes           |
        |------------|---------|-----------------|
        | id         | UUID    | Primary key     |
        | slug       | varchar | URL-friendly ID |
        | title      | varchar | Post title      |
    """)
    assert PITFALL in _ids(art)


def test_fires_username_no_index():
    """Entity has 'username' column with no index declaration."""
    art = _dm("""
        # Data Model

        ### Account

        | Field    | Type    | Notes          |
        |----------|---------|----------------|
        | id       | UUID    | Primary key    |
        | username | varchar | Login handle   |
        | password | varchar | Hashed         |
    """)
    assert PITFALL in _ids(art)


def test_fires_phone_no_index():
    """Entity has 'phone' column with no index declaration."""
    art = _dm("""
        # Data Model

        ### Contact

        | Field  | Type    | Notes          |
        |--------|---------|----------------|
        | id     | UUID    | PK             |
        | phone  | varchar | Contact number |
        | name   | varchar | Full name      |
    """)
    assert PITFALL in _ids(art)


def test_fires_created_at_no_index():
    """Entity has 'created_at' column with no index declaration."""
    art = _dm("""
        # Data Model

        ### Event

        | Field      | Type      | Notes           |
        |------------|-----------|-----------------|
        | id         | UUID      | PK              |
        | kind       | varchar   | Event type      |
        | created_at | timestamp | Creation time   |
    """)
    assert PITFALL in _ids(art)


def test_fires_multiple_entities_some_missing():
    """Multiple entities; only the one missing indexes is flagged."""
    art = _dm("""
        # Data Model

        ### User

        | Field      | Type    | Notes           |
        |------------|---------|-----------------|
        | id         | UUID    | PK              |
        | email      | varchar | User email      |

        #### Indexes

        - idx_users_email ON users(email)

        ### Session

        | Field      | Type      | Notes             |
        |------------|-----------|-------------------|
        | id         | UUID      | PK                |
        | username   | varchar   | Linked username   |
    """)
    ids = _ids(art)
    assert PITFALL in ids
    findings = _data_model_missing_indexes(art, CATALOG)
    assert len(findings) == 1
    assert "Session" in findings[0].message


# ---------------------------------------------------------------------------
# Silent cases — should NOT fire
# ---------------------------------------------------------------------------


def test_silent_no_critical_fields():
    """Entity has no query-critical fields — no finding."""
    art = _dm("""
        # Data Model

        ### Order

        | Field      | Type      | Notes       |
        |------------|-----------|-------------|
        | id         | UUID      | PK          |
        | amount     | decimal   | Total       |
        | notes      | text      | Description |
    """)
    assert PITFALL not in _ids(art)


def test_silent_email_with_index_keyword():
    """Entity has email but also an 'INDEX' declaration — silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field      | Type    | Notes      |
        |------------|---------|------------|
        | id         | UUID    | PK         |
        | email      | varchar | User email |

        #### Indexes

        - INDEX idx_users_email ON users(email)
    """)
    assert PITFALL not in _ids(art)


def test_silent_username_with_idx_prefix():
    """Entity has username but idx_ prefix declares index — silent."""
    art = _dm("""
        # Data Model

        ### Profile

        | Field    | Type    | Notes        |
        |----------|---------|--------------|
        | id       | UUID    | PK           |
        | username | varchar | Login handle |

        idx_profile_username: index on username for fast lookup.
    """)
    assert PITFALL not in _ids(art)


def test_silent_phone_with_btree():
    """Entity has phone but btree index noted — silent."""
    art = _dm("""
        # Data Model

        ### Contact

        | Field | Type    | Notes    |
        |-------|---------|----------|
        | id    | UUID    | PK       |
        | phone | varchar | Phone    |

        Indexes: btree on phone for quick lookup.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_table_rows():
    """Entity has no attribute table rows — skipped."""
    art = _dm("""
        # Data Model

        ### Item

        This entity stores catalog items. It includes email lookups.
    """)
    assert PITFALL not in _ids(art)


def test_silent_critical_field_in_prose_not_table():
    """'email' appears only in prose description, not in a table row — silent."""
    art = _dm("""
        # Data Model

        ### User

        Users are identified by their email address in the application.

        | Field | Type    | Notes      |
        |-------|---------|------------|
        | id    | UUID    | PK         |
        | name  | varchar | Full name  |
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_data_model_artifact():
    """Non data-model artifacts are skipped."""
    from sddgrade.model import ArtifactType
    raw = textwrap.dedent("""
        # Spec

        ### User

        | Field | Type    | Notes      |
        |-------|---------|------------|
        | id    | UUID    | PK         |
        | email | varchar | User email |
    """).strip()
    art = Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_email_with_create_index():
    """Entity has email but 'create index' statement in entity body — silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type    | Notes      |
        |-------|---------|------------|
        | id    | UUID    | PK         |
        | email | varchar | User email |

        create index idx_users_email on users(email);
    """)
    assert PITFALL not in _ids(art)


def test_silent_updated_at_with_composite_index():
    """Entity has updated_at but composite index declared — silent."""
    art = _dm("""
        # Data Model

        ### Post

        | Field      | Type      | Notes            |
        |------------|-----------|------------------|
        | id         | UUID      | PK               |
        | updated_at | timestamp | Last update time |

        composite index on (user_id, updated_at) for feed queries.
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_entities():
    """Data model with no entity sections produces no findings."""
    art = _dm("""
        # Data Model

        This document is a placeholder.
    """)
    assert PITFALL not in _ids(art)
