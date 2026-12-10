# Data Model: Task Export

## Entities

### Task

| Field | Type | Notes |
|-------|------|-------|
| id | string | Stable identifier |
| title | string | Human-readable |
| status | enum | open / in_progress / done |
| owner | string | User id |
| due_date | date \| null | Optional |
| created_at | timestamp | Set at INSERT, immutable |
| updated_at | timestamp | Updated on every modification |

Valid transitions: open → in_progress → done; open → done (direct close).

#### Indexes

- idx_tasks_status ON tasks(status) — filtering by status
- idx_tasks_created_at ON tasks(created_at) — ordered listing / incremental sync
- idx_tasks_updated_at ON tasks(updated_at) — incremental sync

No new entities are introduced by this feature.
