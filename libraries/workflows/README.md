# OpenVerb Workflows

Execute a portable OpenVerb .ov document against a host-provided JavaScript runtime. Uses the published OpenVerb format parser and variable resolver, the official document schema, and the runtime's existing policy and receipt interfaces.

```js
import { runWorkflow } from "@openverb/workflows";

const document = [
  'version: "1.0"',
  'actions:',
  '  - verb: record.list',
  '    returns: records',
  '  - verb: record.summarize',
  '    condition: "${records.count} > 0"',
  '    params: {records: "${step_returns.records.items}"}',
  '    returns: summary',
].join("\n");

const report = await runWorkflow({
  document, runtime,
  actor: { type: "user", id: "workspace-user" },
  context: { tenantId: "workspace" },
});
```

The document can be YAML, JSON text, or an already parsed object. The host supplies the runtime, actor, optional context, inputs, and available library identifiers. Input defaults are filled from the document. Declared library requirements are matched exactly against the host's `availableLibraries` array. Each action is resolved in sequence, and a successful return alias can be referenced as either `${alias.field}` or `${step_returns.alias.field}`. Whole-value references preserve JSON types. Embedded references use the format package's string interpolation. Unknown or forward aliases, duplicate return names, and malformed conditions are rejected before execution. Missing runtime values fail the affected action.

Conditions support a variable reference or literal, optional leading negation, or a single comparison using `==`, `===`, `!=`, `!==`, `>`, `>=`, `<`, or `<=`. Equality is strict and ordering requires numbers. Literals include booleans, null, numbers and quoted strings. Empty strings and the strings "false", "0", and "null" are false in simple truth tests, as are empty arrays. Arbitrary expressions are unsupported. A false condition skips the action without a runtime receipt.

If the document provides a permissions array, effects must be covered by an exact entry, a family prefix, a family wildcard, or "*". The runtime still decides authorization for every executed action. If permissions are omitted, authorization remains with the host runtime. The package checks input and output JSON Schemas independently and verifies the runtime's receipt identity.

The report contains a status, ordered steps and named outputs. Each executed step retains its actual runtime receipt; skipped or unattempted steps have null receipts. A denial, blocked effect, unresolved value or other failure stops the workflow. Completed effects are not automatically reversed and no operation is automatically retried. Preflight errors reject the call before execution.

Use existing adapter runtimes such as OpenVerb Diagrams. For a host that builds its own runtime directly, `createWorkflowRuntime(config)` accepts the published runtime configuration and creates an independent execution boundary per request. The published 2.0.0-beta.3 runtime otherwise reuses receipt IDs when repeatedly invoked on one raw instance. The runner detects repeated IDs and stops.

## Dependencies

Node.js 22 or newer. OpenVerb Format and Runtime 2.0.0-beta.3, Manifest Validator 0.1.0, and AJV. The official document schema is bundled from the OpenVerb framework's format package source under its MIT license because the published npm format package lacks that JSON file. This avoids the published ESM validator's missing schema path while retaining the original contract.

```sh
npm install @openverb/workflows
```

The example additionally installs `@openverb/diagrams@0.1.0`.
