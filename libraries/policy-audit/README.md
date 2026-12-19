# OpenVerb Policy Audit

Audit authorization evidence from OpenVerb JavaScript runtimes and probe a host's policy against explicit expectations. Works with the official OpenVerb policy engine, runtime events, and stored receipts.

```js
import { auditPolicyEvidence, auditPolicyCases } from "@openverb/policy-audit";

const report = auditPolicyEvidence({
  verbs: declaredVerbs,
  receipts: savedReceipts,
  events: savedEvents,
  expectations: [
    { executionId: "execution-id", decision: "deny", code: "role_denied" },
  ],
});

const matrix = await auditPolicyCases({
  verbs: declaredVerbs,
  policy: applicationPolicy,
  cases: [{
    name: "viewer cannot write",
    verbId: "record.write",
    verbVersion: "0.1.0",
    actor: { id: "viewer", type: "user", roles: ["viewer"] },
    context: { tenantId: "example", planId: "reader" },
    expect: { decision: "deny", code: "role_denied" },
  }],
});
```

## Evidence audit

Provide all receipts and events for the selected execution set. The utility correlates by runtime execution ID and validates receipt fields, event fields, policy decision payloads and verb versions. It reports duplicate receipts, orphan events, missing or contradictory decisions, unexpected handler errors, unknown verb versions, and differences from optional host-supplied expectations. An error receipt may have no policy event when validation or policy evaluation failed before a decision was recorded. Successful and denied receipts require a matching policy event. Error receipts for known verbs require the runtime error event.

The report contains `ok`, findings, execution summaries, and declared-effect totals split by recorded allow, deny, or unresolved decision. Historical definitions may include multiple versions of the same verb. A missing historical definition is reported instead of applying the latest effects to old executions. Duplicate IDs are reported and counted once. No receipts produce a finding.

All evidence is supplied by the host. The package does not infer actual side effects, verify receipt signatures, reconstruct missing events, or establish an authorization grant from an allow event alone. Store events alongside receipts to make historical audits possible.

## Authorization cases

Cases call the supplied policy with a declared verb, actor, and context. They verify expected allow/deny decisions and require an exact denial code for denied cases. The output lists case results and passing allow/deny counts per declared verb version, including untested definitions. Policy callbacks should use isolated test configuration and quota data because they may consult external state. Verb handlers are never invoked.

Install with `npm install @openverb/policy-audit`. The example requires the published OpenVerb policy and runtime packages (2.0.0-beta.3) and Receipt Store (0.1.0). The package itself uses the published Manifest Validator to check verb definitions.
