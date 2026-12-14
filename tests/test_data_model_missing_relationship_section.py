"""Tests for DATA-MODEL-MISSING-RELATIONSHIP-SECTION pitfall.

Fires when a data-model artifact has 3+ entities but no section heading
describing entity relationships (Relationships, ER diagram, Relational Model,
Associations, Entity-Relationship, Entity Relations, Data Relations).

Sources: ISO 29148 §5.2.3; Chen ER notation; Crow's Foot; Canon Volere data view.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _data_model_missing_relationship_section
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "DATA-MODEL-MISSING-RELATIONSHIP-SECTION"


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
    return [f.pitfall_id for f in _data_model_missing_relationship_section(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases — 3+ entities, no relationship section
# ---------------------------------------------------------------------------


def test_fires_three_entities_no_relationship_section():
    """3 entities with no Relationships section → fires."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Order

        | Field   | Type | Notes |
        |---------|------|-------|
        | id      | UUID | PK    |
        | user_id | UUID | FK    |

        ### Product

        | Field | Type    | Notes |
        |-------|---------|-------|
        | id    | UUID    | PK    |
        | name  | varchar | Name  |
    """)
    assert PITFALL in _ids(art)


def test_fires_four_entities_no_relationship_section():
    """4 entities with no relationship vocabulary → fires."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Order

        | Field   | Type | Notes |
        |---------|------|-------|
        | id      | UUID | PK    |

        ### Product

        | Field | Type    | Notes |
        |-------|---------|-------|
        | id    | UUID    | PK    |

        ### Category

        | Field | Type    | Notes |
        |-------|---------|-------|
        | id    | UUID    | PK    |
        | name  | varchar | Label |
    """)
    assert PITFALL in _ids(art)


def test_fires_message_contains_entity_count():
    """Finding message mentions relationship section."""
    art = _dm("""
        # Data Model

        ### Alpha

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Beta

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Gamma

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |
    """)
    findings = _data_model_missing_relationship_section(art, CATALOG)
    assert findings
    assert "relationship" in findings[0].message.lower()


def test_fires_at_line_1():
    """Finding reports line=1 (aggregate, not per-entity)."""
    art = _dm("""
        # Data Model

        ### A

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### B

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### C

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |
    """)
    findings = _data_model_missing_relationship_section(art, CATALOG)
    assert findings
    assert findings[0].line == 1


def test_fires_exactly_three_entities():
    """Exactly 3 entities (the minimum) triggers the check."""
    art = _dm("""
        # Data Model

        ### X

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Y

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Z

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |
    """)
    assert PITFALL in _ids(art)


# ---------------------------------------------------------------------------
# Silent cases — relationship section present or fewer than 3 entities
# ---------------------------------------------------------------------------


def test_silent_with_relationships_section():
    """3 entities with a 'Relationships' section → silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Order

        | Field   | Type | Notes |
        |---------|------|-------|
        | id      | UUID | PK    |
        | user_id | UUID | FK    |

        ### Product

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## Relationships

        - User 1:N Order — a user may have many orders
        - Order N:M Product via OrderItem
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_entity_relationship_section():
    """3 entities with 'Entity-Relationship' heading → silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Post

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Comment

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## Entity-Relationship Diagram

        User 1:N Post; Post 1:N Comment
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_er_diagram_section():
    """3 entities with 'ER Diagram' heading → silent."""
    art = _dm("""
        # Data Model

        ### Customer

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Invoice

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### LineItem

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## ER Diagram

        Customer 1:N Invoice; Invoice 1:N LineItem
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_relational_model_section():
    """3 entities with 'Relational Model' heading → silent."""
    art = _dm("""
        # Data Model

        ### A

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### B

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### C

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## Relational Model

        A references B; B references C
    """)
    assert PITFALL not in _ids(art)


def test_silent_with_associations_section():
    """3 entities with 'Associations' heading → silent."""
    art = _dm("""
        # Data Model

        ### X

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Y

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Z

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## Associations

        X 1:N Y; Y 1:N Z
    """)
    assert PITFALL not in _ids(art)


def test_silent_fewer_than_three_entities():
    """2 entities — guard not met → silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Order

        | Field   | Type | Notes |
        |---------|------|-------|
        | id      | UUID | PK    |
        | user_id | UUID | FK    |
    """)
    assert PITFALL not in _ids(art)


def test_silent_one_entity():
    """Single entity — guard not met → silent."""
    art = _dm("""
        # Data Model

        ### Task

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_entities():
    """No entities → silent."""
    art = _dm("""
        # Data Model

        Just some prose with no entity tables.
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_data_model_artifact():
    """Non-data-model artifact → never fires."""
    from sddgrade.model import ArtifactType
    raw = textwrap.dedent("""
        # Spec

        ### Entity1

        | Field | Type |
        |-------|------|
        | id    | UUID |

        ### Entity2

        | Field | Type |
        |-------|------|
        | id    | UUID |

        ### Entity3

        | Field | Type |
        |-------|------|
        | id    | UUID |
    """).strip()
    art = Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_entity_relations_heading():
    """'Entity Relations' heading silences the check."""
    art = _dm("""
        # Data Model

        ### P

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### Q

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ### R

        | Field | Type | Notes |
        |-------|------|-------|
        | id    | UUID | PK    |

        ## Entity Relations

        P 1:N Q; Q 1:1 R
    """)
    assert PITFALL not in _ids(art)
