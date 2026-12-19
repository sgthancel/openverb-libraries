# OpenVerb Secrets

Bind host-managed credential aliases to specific OpenVerb verb versions and resolve them only from trusted runtime handlers.

```js
import { SecretResolver, createEnvironmentSecretProvider, createSecretRuntime } from "@openverb/secrets";

const resolver = new SecretResolver({
  providers: [{ id: "environment", resolve: createEnvironmentSecretProvider({
    variables: { apiToken: "SERVICE_API_TOKEN" },
  }) }],
  bindings: [{
    verbId: "service.call", verbVersion: "0.1.0",
    alias: "credential", providerId: "environment", key: "apiToken",
  }],
  authorize: ({ actor, context }) =>
    actor.id === "service-worker" && context.tenantId === "workspace",
});

const runtime = createSecretRuntime({
  verbs, policy, resolver,
  handlers: {
    "service/call": async ({ adapters }, args) =>
      adapters.secrets.use("credential", (token) => callService(token, args)),
  },
});
```

The host provides credential sources and exact per-verb-version alias bindings. The existing OpenVerb runtime policy runs before the handler; every secret lookup also requires an affirmative host authorization decision. A provider may read from a host-controlled secret manager or the explicit environment-variable adapter. Providers receive the bound key and authenticated execution context. Values are resolved on demand so the host can rotate them without rebuilding the runtime.

Secrets are passed only to the trusted handler callback, outside request arguments and ordinary runtime receipts. Scopes close once the handler completes; handlers must await their credential operations. The wrapper blocks ordinary plaintext secret occurrences in handler results and events, suppresses secret-bearing logger calls, and replaces secret-bearing errors with a generic message. Provider and authorization failures are sanitized. An optional `onAccess` callback receives verb, alias, actor, tenant, and outcome metadata without the credential or provider key.

These protections address accidental plaintext exposure by trusted handlers. They cannot prevent a malicious handler from encoding, storing, transmitting or otherwise leaking a secret outside the wrapper, and they do not erase JavaScript strings from memory. Hosts must authenticate actors, authorize provider access, configure an appropriate external vault where needed, and avoid passing credentials in ordinary workflow inputs. See the [OWASP Secrets Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).

Requires Node.js 22 or newer. Uses the published OpenVerb Runtime and Manifest Validator packages.

```sh
npm install @openverb/secrets
```
