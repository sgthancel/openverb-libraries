# OpenVerb Conformance

Run repeatable execution fixtures against the host's real OpenVerb JavaScript runtime. Use it to check published library manifests, adapter coverage, expected outcomes, policy behavior, output schemas and receipt consistency.

```js
import { runConformance } from "@openverb/conformance";

const report = await runConformance({
  verbs: declaredVerbs,
  runtime,
  fixtures: [{
    name: "list records",
    request: {
      verbId: "record.list",
      args: {},
      actor: { type: "user", id: "tester" },
      context: { tenantId: "test" },
    },
    expect: { status: "ok", result: { records: [] } },
  }],
});
if (!report.ok) {
  console.error(JSON.stringify(report, null, 2));
  process.exitCode = 1;
}
```

## Fixtures and coverage

- A success fixture requires an exact expected result or a `checkResult(result)` function returning true.
- A denial fixture requires the expected denial code, and an error fixture requires an expected substring of the error message.
- An optional `verify(response)` function may check external state or effects and must return true. Fixtures run sequentially against the supplied runtime. Use isolated test data and the actual application handlers.
- Every supported declared verb must have a passing success fixture. Fixture names must be unique; fixtures cannot silently claim coverage for an unknown or unsupported verb.
- For a partial adapter, pass `unsupported: { "verb.id": "reason" }`. These verbs must be absent from runtime introspection and are explicitly reported as unsupported.
- If the host can enumerate handler registrations, pass `handlerIds: Object.keys(handlers)` to check missing and undeclared handler references in both directions.

The report contains `ok`, global issues, individual fixture outcomes, and coverage entries. Runtime introspection is checked against declared core fields. Results are validated with AJV independently of runtime output warnings. Receipt and policy-event checks include actor, tenant, verb version, status, execution ID uniqueness and event association. Invalid inputs must fail before policy evaluation.

The published 2.0.0-beta.3 runtime reuses an execution ID when repeatedly executing on the same raw runtime instance. This package flags that behavior. The demo uses the published Diagrams adapter, whose runtime wrapper establishes fresh execution boundaries while retaining application state. It also deliberately tests the raw runtime's duplicate receipt failure and a schema-invalid output.

The current harness targets JavaScript runtime execution. It uses the published Manifest Validator for contract validation. It does not generate fixtures or prove behavior beyond the supplied assertions.

```sh
npm install @openverb/conformance
```

The example additionally requires `@openverb/diagrams@0.1.0` and `@openverb/runtime@2.0.0-beta.3`.
