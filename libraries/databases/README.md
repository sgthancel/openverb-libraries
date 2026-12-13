# OpenVerb Databases

OpenVerb actions for inspecting and querying local SQLite databases.

Create a `SQLiteSession(source)` with a SQLite database file selected by the host. It uses Python's standard-library SQLite driver and the published Python OpenVerb executor.

| Verb | What it does |
| --- | --- |
| `schema.inspect` | Lists tables and views. |
| `table.describe` | Shows column names, declared types, explicit NOT NULL flags, and primary-key positions. |
| `query.execute` | Executes one read-only query with optional positional parameters and a row limit. |

Use SQLite `?` placeholders for values. Query results preserve column order and represent binary cells as `{"type": "blob", "base64": "..."}`. Queries default to 100 rows, accept up to 1,000 rows, and indicate truncation when additional rows exceed the row or response budget. The adapter applies a SQLite execution deadline while running queries. It supports standard read queries and common scalar, aggregate, window, date, and JSON functions. Database attachments, changes to database state, and loading extensions are outside this adapter's scope.

```sh
python -m pip install ./libraries/databases
python libraries/databases/examples/demo.py
```
