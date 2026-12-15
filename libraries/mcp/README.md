# OpenVerb MCP

Expose selected public OpenVerb actions as tools in an MCP client. The local server uses stdio and the OpenVerb runtime continues to own validation, policy checks, execution, and receipts.

```json
{
  "servers": {
    "openverb": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "@openverb/mcp@0.1.0"]
    }
  }
}
```

The default command exposes one read-only installation check. To connect real actions, add `--config` and the absolute path to a trusted local ECMAScript module to the client arguments. The module's default export supplies `runtime`, `verbs`, `allowedVerbIds`, `actor`, and optionally `context`. It runs as local application code. Keep diagnostics on stderr so stdout carries only MCP messages.

The allowlist controls tool discovery and dispatch. The host supplies the actor and context. Each call returns its result or status with the OpenVerb execution receipt ID. For writes, use the host's review and policy flow to approve exact arguments independently of the model. See the [reviewed write example](examples/host.mjs) for a fixed, single-use approval fixture.

From an installed package, run `node node_modules/@openverb/mcp/examples/demo.mjs` for the stdio client demo.

## Release

Publish the package to npm first. Then run **Register OpenVerb MCP** from `main` in GitHub Actions. The workflow installs the exact public npm release and checks it with an MCP client. Select **Publish this release to the official MCP Registry** to submit the matching `server.json` using GitHub OIDC.
