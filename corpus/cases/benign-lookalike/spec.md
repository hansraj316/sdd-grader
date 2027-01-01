# Feature Specification: Catalog Bulk Import

## Problem Statement

Operations teams currently add new products one at a time through a manual entry form.
When a supplier sends a catalog update with thousands of SKUs, the manual flow is
impractical — taking days and introducing data-entry errors. A bulk import capability
lets operations upload a file and have the catalog updated automatically and reliably.

## Scope

This specification covers the bulk catalog import feature for the operations web interface.
In scope: CSV/TSV file uploads, row-level validation, and asynchronous import with progress
reporting. Multi-format support (XML, Excel) and real-time streaming imports are out of scope
for this release.

## Stakeholders

- Operations Manager: uploads catalog files; primary concern is import speed and error reporting.
- Product Team: consumes the updated catalog; primary concern is data integrity and completeness.

## User Scenarios & Testing

### User Story 1 - Import a catalog file (Priority: P1)

**Independent Test**: This story can be verified on its own and still delivers value.

As an operations manager, I want to import a product catalog file so that new
products appear without manual entry.

**Acceptance criteria**

- Given a valid catalog file of up to 50,000 rows, when I import it, then every row
  appears in the catalog within 10 minutes.
- Given a file containing invalid rows, when I import it, then each invalid row is
  reported with its line number plus a reason code, while valid rows still import.

### Edge Cases

- A file exceeding 50,000 rows is rejected before any row is processed.
- Two imports of the same file produce no duplicate products (idempotent by SKU).

## Requirements

### Functional Requirements

- FR-001: The system shall import catalog files of up to 50,000 rows within 10 minutes.
- FR-002: The system shall keep p95 import-status latency under 500 ms while an import is running.
- FR-003: The system shall remain scalable to 250,000 imported rows per day without exceeding the 10-minute window per file.
- FR-004: The system shall report every rejected row with its line number plus one reason code drawn from the documented list.

### Non-Functional Requirements

- NFR-001: The operations import interface shall conform to WCAG 2.1 Level AA (keyboard navigation and screen reader compatibility required).

## External Interfaces

- **File upload endpoint**: The browser submits the catalog file via a multipart POST to `/api/catalog/import`; the server returns a job ID for status polling.
- **Import status API**: Clients poll `GET /api/catalog/import/{job_id}/status` for progress and completion; response conforms to the existing API envelope schema.
- **SSO provider**: The operations interface authenticates via the organisation's existing SAML 2.0 SSO; the import service trusts the SSO session cookie.

## Success Criteria

### Measurable Outcomes

- 99% of 50,000-row imports complete within 10 minutes.
- 100% of rejected rows carry a line number plus a reason code.

## Acceptance Criteria

- Given a valid catalog file of up to 50,000 rows, when import is triggered, then every
  row appears in the catalog within 10 minutes and the status endpoint returns "complete".
- Given a file with invalid rows, when import is triggered, then each invalid row is
  reported with its line number and a reason code, while valid rows still import.
- Given a file exceeding 50,000 rows, when upload is attempted, then it is rejected
  before any row is processed and the operations manager receives a clear error message.

## Out of Scope

- A simple quick-add form for single products (the existing manual flow already covers this).
- Making the import faster than the 10-minute target is not a goal for this release.

## Assumptions and Constraints

- The catalog file format is CSV (UTF-8, comma-delimited); other formats fall outside the scope of this release.
- The import service runs within the existing cloud infrastructure (AWS); this release introduces no new cloud providers.
- The system supports files up to 50,000 rows; larger imports belong to a separate bulk-load project.
- The operations manager authenticates through the existing SSO before accessing the import UI.

## Glossary

- SKU: Stock Keeping Unit — the unique identifier for a product in the catalog.
- FR: Functional Requirement — a statement of system behaviour.
- NFR: Non-Functional Requirement — a quality attribute (performance, latency, etc.).
- p95 latency: the 95th-percentile import-status API response time under load.

## Revision History

| Version | Date       | Author     | Change                             |
|---------|------------|------------|------------------------------------|
| 1.0     | 2024-03-01 | Team       | Initial draft                      |
| 1.1     | 2024-03-15 | Team       | Added scalability requirement      |
