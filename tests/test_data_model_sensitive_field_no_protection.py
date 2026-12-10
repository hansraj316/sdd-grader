"""Tests for DATA-MODEL-SENSITIVE-FIELD-NO-PROTECTION pitfall.

Fires when a data-model entity has credential or sensitive-PII fields
(password, ssn, credit_card, dob, national_id, cvv, etc.) but no protection
annotation (encrypt/hash/mask/PII/GDPR) in the entity section.

Sources: GDPR Article 25; CCPA §1798.100; NIST SP 800-122; OWASP Testing Guide v4.3.
"""
from __future__ import annotations

import textwrap

from sddgrade.adapters.base import parse_sections
from sddgrade.catalog import load_catalog
from sddgrade.engine.lint import _data_model_sensitive_field_no_protection
from sddgrade.model import Artifact, ArtifactType

CATALOG = load_catalog()
PITFALL = "DATA-MODEL-SENSITIVE-FIELD-NO-PROTECTION"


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
    return [f.pitfall_id for f in _data_model_sensitive_field_no_protection(art, CATALOG)]


# ---------------------------------------------------------------------------
# Firing cases — entity has sensitive field but no protection annotation
# ---------------------------------------------------------------------------


def test_fires_password_no_protection():
    """Entity has 'password' column with no hash/encrypt annotation."""
    art = _dm("""
        # Data Model

        ### User

        | Field    | Type    | Notes          |
        |----------|---------|----------------|
        | id       | uuid    | PK             |
        | username | varchar | login name     |
        | password | varchar | user password  |
    """)
    assert PITFALL in _ids(art)


def test_fires_ssn_no_protection():
    """Entity has 'ssn' column with no protection annotation."""
    art = _dm("""
        # Data Model

        ### Person

        | Field | Type    | Notes               |
        |-------|---------|---------------------|
        | id    | uuid    | PK                  |
        | name  | varchar | full name           |
        | ssn   | char(9) | social security num |
    """)
    assert PITFALL in _ids(art)


def test_fires_credit_card_no_protection():
    """Entity has 'credit_card' column with no protection annotation."""
    art = _dm("""
        # Data Model

        ### Payment

        | Field       | Type    | Notes       |
        |-------------|---------|-------------|
        | id          | uuid    | PK          |
        | amount      | decimal | payment amt |
        | credit_card | varchar | card number |
    """)
    assert PITFALL in _ids(art)


def test_fires_dob_no_protection():
    """Entity has 'dob' column with no protection annotation."""
    art = _dm("""
        # Data Model

        ### Profile

        | Field | Type | Notes        |
        |-------|------|--------------|
        | id    | uuid | PK           |
        | dob   | date | date of birth|
    """)
    assert PITFALL in _ids(art)


def test_fires_national_id_no_protection():
    """Entity has 'national_id' column with no protection annotation."""
    art = _dm("""
        # Data Model

        ### KycRecord

        | Field       | Type    | Notes            |
        |-------------|---------|------------------|
        | id          | uuid    | PK               |
        | national_id | varchar | govt ID number   |
    """)
    assert PITFALL in _ids(art)


def test_fires_cvv_no_protection():
    """Entity has 'cvv' column with no protection annotation."""
    art = _dm("""
        # Data Model

        ### CardDetail

        | Field | Type    | Notes             |
        |-------|---------|-------------------|
        | id    | uuid    | PK                |
        | cvv   | char(3) | card verify value |
    """)
    assert PITFALL in _ids(art)


def test_fires_multi_entity_only_unprotected():
    """Only the entity lacking protection fires; protected entity is silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field    | Type    | Notes                              |
        |----------|---------|------------------------------------|
        | id       | uuid    | PK                                 |
        | password | varchar | stored as bcrypt hash (cost=12)    |

        ### Payment

        | Field       | Type    | Notes       |
        |-------------|---------|-------------|
        | id          | uuid    | PK          |
        | credit_card | varchar | card number |
    """)
    findings = _data_model_sensitive_field_no_protection(art, CATALOG)
    assert any(f.pitfall_id == PITFALL for f in findings), "Payment should fire"
    msg = next(f.message for f in findings if f.pitfall_id == PITFALL)
    assert "Payment" in msg, "finding should name Payment entity"
    assert "User" not in msg, "User entity has bcrypt annotation so should not fire"


# ---------------------------------------------------------------------------
# Silent cases — no sensitive field, or protection annotation present
# ---------------------------------------------------------------------------


def test_silent_password_with_bcrypt(catalog=CATALOG):
    """Password field annotated with bcrypt in Notes is silent."""
    art = _dm("""
        # Data Model

        ### User

        | Field    | Type    | Notes                           |
        |----------|---------|---------------------------------|
        | id       | uuid    | PK                              |
        | password | varchar | bcrypt hash (cost=12); raw never stored |
    """)
    assert PITFALL not in _ids(art)


def test_silent_password_hash_field_with_hashed_note(catalog=CATALOG):
    """password_hash field with 'hashed credential' in Notes is silent."""
    art = _dm("""
        # Data Model

        ### Account

        | Field         | Type    | Notes              |
        |---------------|---------|--------------------|
        | id            | uuid    | PK                 |
        | password_hash | varchar | hashed credential  |
    """)
    assert PITFALL not in _ids(art)


def test_silent_credit_card_encrypted(catalog=CATALOG):
    """credit_card field with encrypted annotation is silent."""
    art = _dm("""
        # Data Model

        ### Payment

        | Field       | Type    | Notes                        |
        |-------------|---------|------------------------------|
        | id          | uuid    | PK                           |
        | credit_card | varchar | encrypted at rest AES-256-GCM|
    """)
    assert PITFALL not in _ids(art)


def test_silent_ssn_with_mask(catalog=CATALOG):
    """ssn field with masking annotation is silent."""
    art = _dm("""
        # Data Model

        ### Person

        | Field | Type    | Notes                       |
        |-------|---------|-----------------------------|
        | id    | uuid    | PK                          |
        | ssn   | char(9) | masked in display; encrypted|
    """)
    assert PITFALL not in _ids(art)


def test_silent_dob_with_pii_section_prose(catalog=CATALOG):
    """dob field silent when entity section prose mentions PII/GDPR."""
    art = _dm("""
        # Data Model

        ### Profile

        PII fields encrypted at rest per GDPR Article 25.

        | Field | Type | Notes        |
        |-------|------|--------------|
        | id    | uuid | PK           |
        | dob   | date | date of birth|
    """)
    assert PITFALL not in _ids(art)


def test_silent_no_sensitive_fields(catalog=CATALOG):
    """Entity with no sensitive fields is silent."""
    art = _dm("""
        # Data Model

        ### Task

        | Field      | Type      | Notes            |
        |------------|-----------|------------------|
        | id         | uuid      | PK               |
        | title      | varchar   | task title       |
        | status     | enum      | open/done        |
        | created_at | timestamp | set at insert    |
    """)
    assert PITFALL not in _ids(art)


def test_silent_non_data_model_artifact(catalog=CATALOG):
    """Check does not fire on non-data-model artifacts."""
    raw = textwrap.dedent("""
        ### User
        | password | varchar | password field |
    """).strip()
    art = Artifact(
        path="spec.md",
        type=ArtifactType.SPEC,
        feature_id="test",
        raw=raw,
        sections=parse_sections(raw),
    )
    assert PITFALL not in _ids(art)


def test_silent_no_entities(catalog=CATALOG):
    """Data model with no entity headings is silent."""
    art = _dm("""
        # Data Model

        No entities defined yet. This is a placeholder.
    """)
    assert PITFALL not in _ids(art)


def test_silent_national_id_with_argon2(catalog=CATALOG):
    """national_id with Argon2 annotation in entity section is silent."""
    art = _dm("""
        # Data Model

        ### KycRecord

        Security: national_id stored as Argon2id hash; raw value never persisted.

        | Field       | Type    | Notes            |
        |-------------|---------|------------------|
        | id          | uuid    | PK               |
        | national_id | varchar | govt ID          |
    """)
    assert PITFALL not in _ids(art)
