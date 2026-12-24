# OpenVerb Libraries

A standalone monorepo for new domain libraries for OpenVerb, the open standard for AI actions. Existing OpenVerb repositories are upstream references and dependencies.

The [OpenVerb Python Core](packages/python-core/) is maintained here alongside its Python library consumers. Core 0.2 adds typed validation, governed execution, approval hooks, and JavaScript-compatible receipts. See [the compatibility checks](tools/check_python_compat.py).

The [OpenVerb Python MCP bridge](packages/python-mcp/) exposes host-selected actions from these libraries to MCP clients through the governed Python runtime. Its [MCP compatibility suite](tools/check_python_mcp_compat.py) exercises the installed Python libraries using an MCP client and server.

| Library | Status | Implementation |
|---|---|---|
| [Spreadsheets](libraries/spreadsheets/) | Pilot | Python adapter for local XLSX workbooks |
| [CAD](libraries/cad/) | Pilot | Python adapter for local DXF drawings |
| [Documents](libraries/documents/) | Pilot | Python adapter for local DOCX templates |
| [PDF](libraries/pdf/) | Pilot | Python adapter for local PDF forms and packets |
| [Email](libraries/email/) | Pilot | Python adapter for Gmail threads and reply drafts |
| [Calendar](libraries/calendar/) | Pilot | Python adapter for Google Calendar availability and booking |
| [Cloud Drive](libraries/cloud-drive/) | Pilot | Python adapter for Google Drive discovery and reader access |
| [Presentations](libraries/presentations/) | Pilot | Python adapter for PowerPoint slide and table templates |
| [Messaging](libraries/messaging/) | Pilot | Python adapter for Slack search and approved thread replies |
| [Browser](libraries/browser/) | npm pilot | Playwright adapter for OpenVerb browser and form actions |
| [Desktop Windows](libraries/desktop-windows/) | Pilot | Python adapter for native Win32 window management |
| [Databases](libraries/databases/) | Pilot | Python adapter for read-only SQLite inspection and queries |
| [Dashboards](libraries/dashboards/) | npm pilot | In-memory views, filters, chart data, and CSV export |
| [Design](libraries/design/) | npm pilot | SVG artboard and layer editing |
| [Diagrams](libraries/diagrams/) | npm pilot | Directed process graphs and Graphviz DOT export |
| [Issue Tracking](libraries/issue-tracking/) | Pilot | Python adapter for GitHub issue search and approved reports |
| [Knowledge Base](libraries/knowledge-base/) | Pilot | Python adapter for searching and reading host-supplied articles |
| [Notebooks](libraries/notebooks/) | Pilot | Python adapter for Jupyter inspection and saved text output |
| [Video Editing](libraries/video-editing/) | npm pilot | FFmpeg adapter for footage trimming, ordering, captioning, and MP4 export |
| [3D](libraries/3d/) | npm pilot | GLB scene inspection, transforms, material assignment, and export |
| [Workspace Patches](libraries/workspace-patches/) | npm pilot | Reviewed local file moves and undo |
| [Parcels](libraries/parcels/) | Pilot | GeoJSON parcel lookup and adjacency, with a MassGIS preset |
| [QTI](libraries/qti/) | Pilot | Single-answer multiple-choice quiz export to QTI 1.2 ZIP |
| [MCP](libraries/mcp/) | npm pilot | Expose selected OpenVerb actions through a local MCP server |
| [Receipt Store](libraries/receipt-store/) | npm pilot | Record and query OpenVerb execution receipts in SQLite |
| [Preview Report](libraries/preview-report/) | npm pilot | Render selected preview evidence as offline HTML and issue drafts |
| [OpenAPI](libraries/openapi/) | npm pilot | Convert selected API operations into OpenVerb action definitions |
| [Tabular](libraries/tabular/) | Pilot | Profile and validate delimited data and export accepted/rejected records |
| [Reconciliation](libraries/reconciliation/) | Pilot | Exact composite-key matching, discrepancy reports, and JSON export |
| [OCR](libraries/ocr/) | Pilot | Local image text recognition, line coordinates, confidence, and text export |
| [Verb Catalog](libraries/verb-catalog/) | npm pilot | Search and inspect supplied JavaScript and Python verb definitions |
| [Manifest Validator](libraries/manifest-validator/) | npm pilot | Validate verb definitions and review declared contract changes |
| [Conformance](libraries/conformance/) | npm pilot | Runtime fixture execution, coverage, schema, policy, and receipt checks |
| [Workflows](libraries/workflows/) | npm pilot | Execute OpenVerb documents with sequential actions, conditions, and receipts |
| [Policy Audit](libraries/policy-audit/) | npm pilot | Audit recorded policy decisions, receipts, declared effects, and authorization cases |
| [Approvals](libraries/approvals/) | npm pilot | Expiring human approvals for exact, single-use runtime requests |
| [Replay](libraries/replay/) | npm pilot | Record and replay execution fixtures with behavioral regression reports |
| [Observability](libraries/observability/) | npm pilot | OpenTelemetry traces, execution metrics, and outcome monitoring |
| [Scheduler](libraries/scheduler/) | npm pilot | One-time, interval, and timezone-aware scheduled OpenVerb workflows |
| [Webhooks](libraries/webhooks/) | npm pilot | Authenticate incoming webhook deliveries and dispatch OpenVerb workflows |
| [Job Queue](libraries/job-queue/) | npm pilot | Persistent SQLite workflow jobs and bounded concurrent workers |
| [Secrets](libraries/secrets/) | npm pilot | Scoped secret providers and credential access for OpenVerb handlers |
| [Data Transform](libraries/data-transform/) | Pilot | Ordered CSV and TSV transformations, normalization, preview, and export |
| [Audio](libraries/audio/) | Pilot | Local audio editing, WAV/FLAC export, and optional speech transcription |
| [Forms](libraries/forms/) | Pilot | JSON Schema validation, submission collection, and JSON export |
| [Rate Limit](libraries/rate-limit/) | npm pilot | Host-configured action quotas and scoped fixed-window enforcement |
| [Idempotency](libraries/idempotency/) | npm pilot | Persistent scoped execution claims and replay of recorded results |
| [Events](libraries/events/) | npm pilot | Scoped subscriptions and asynchronous runtime event dispatch |
| [Checkpoints](libraries/checkpoints/) | npm pilot | Durable sequential workflow progress and safe action replay |
| [Notifications](libraries/notifications/) | npm pilot | Durable tenant-scoped execution and approval notification delivery |
| [Inventory](libraries/inventory/) | Pilot | Persistent product and location records, stock balances, and atomic stock movements |
| [Product Catalog](libraries/product-catalog/) | Release candidate | Product metadata, categories, SKU variants and exact currency prices, with Inventory integration |
| [Orders](libraries/orders/) | Release candidate | Persistent customer orders, Catalog price snapshots and retry-safe Inventory fulfillment |
| [Invoicing](libraries/invoicing/) | Pilot | Exact invoice calculations and persistent draft, issue, and void records |
| [Accounting](libraries/accounting/) | Pilot | Persistent double-entry journal, account balances, and trial balances |
| [Expenses](libraries/expenses/) | Pilot | Persistent expense submissions, categorization, review decisions, and grouped reports |
| [Procurement](libraries/procurement/) | Pilot | Suppliers, reviewed purchase requests, orders, and partial goods receipts |
| [Helpdesk](libraries/helpdesk/) | Pilot | Persistent support tickets, assignments, conversations, and resolution history |
| [Booking](libraries/booking/) | Pilot | Persistent resource availability, capacity-limited reservations, rescheduling, and cancellations |
| [Project Management](libraries/project-management/) | Pilot | Persistent projects, milestones, tasks, dependencies, and progress summaries |

Each library keeps its canonical OpenVerb manifest, adapter, examples, tests, and package metadata together. Each releasable package has its own version and build artifact. A draft is a workspace entry while its verb contract and implementation are developed.

## Run the spreadsheet pilot

From the repo root with Python 3.11 or newer:

```sh
python -m venv .venv
# Use .venv/Scripts/activate on Windows (activate.bat in Command Prompt).
source .venv/bin/activate
python -m pip install ./libraries/spreadsheets
python libraries/spreadsheets/examples/demo.py
python -m unittest discover -s libraries/spreadsheets/tests -v
```

See the [document packet example](examples/document-packets/) for a workflow that combines the published Documents and PDF adapters.

See the [purchasing reference application](examples/purchasing/) for a complete, recoverable procurement workflow combining Inventory, Procurement and Accounting with the governed Python runtime.

## Add a library

```sh
python tools/new_library.py documents --description "OpenVerb actions for document editing"
python tools/check_libraries.py
```

Add verb definitions to the generated `verbs.json`, register handlers with the [OpenVerb Python executor](https://www.openverb.org/guides/python-ai-agent), and document the result fields and errors. Add at least one example that runs against the installed package and demonstrates the workflow. The current scaffold targets Python. Other adapters and distributions can reuse the same JSON manifest.

## Build an individual release artifact

```sh
python tools/check_libraries.py --release spreadsheets
python -m pip wheel --no-deps ./libraries/spreadsheets -w dist
```

CI builds and installs each pilot wheel in clean environments on Windows and Linux. It runs the spreadsheet tests and the workflow demos. Artifact upload to a package registry is a separate step.

See the [sales reference workflow](examples/sales/) for Catalog pricing, governed Orders fulfillment, Inventory stock movements, and draft invoicing with safe retries.
