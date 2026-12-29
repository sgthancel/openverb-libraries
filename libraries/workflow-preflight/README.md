# OpenVerb Workflow Preflight

Check a portable OpenVerb workflow against the verb definitions, input values, and available libraries in a host.

```js
import { preflightWorkflow } from "@openverb/workflow-preflight";

const result = await preflightWorkflow({
  document, definitions: await runtime.introspect(), inputs, availableLibraries,
});
```

Preflight reuses the published Workflows runner with a guard at dispatch. It accepts YAML, JSON text, or a document object. Global errors include missing libraries, unknown verbs, malformed conditions, and invalid or forward references. For steps that can be evaluated independently, it checks conditions, permissions, and resolved action arguments.

- `ready` includes a concrete action suitable for Action Plan review.
- `skipped` means the condition evaluated to false.
- `deferred` means the step depends on earlier action results.
- `blocked` and `error` include diagnostics for steps preflight could inspect.

A valid result means preflight found no errors in what it could check. The host still applies runtime policy, approvals, live-state checks, and output validation during execution. Ready actions can include steps after a deferred or invalid step. Review them as individual actions, and execute the original document through Workflows.

```sh
npm install @openverb/workflow-preflight @openverb/workflows@0.1.0 @openverb/action-plan@0.1.0
node node_modules/@openverb/workflow-preflight/examples/demo.mjs
```
