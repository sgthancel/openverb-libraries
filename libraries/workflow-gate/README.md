# OpenVerb Workflow Gate

Use an approved baseline to check a candidate run in CI. Supply JSON files with a `workflow` summary from Workflow Report and an `artifacts` manifest from Artifact Manifest.

```sh
npx openverb-workflow-gate baseline.json candidate.json
npx openverb-workflow-gate baseline.json candidate.json sales-total
```

An optional artifact name permits a content change for that existing output. New files, removed files, media type changes, and workflow outcome changes still fail. The CLI prints JSON and exits with 0 for a pass, 1 for differences, and 2 for invalid input or usage errors. JavaScript callers can use `checkWorkflowGate({ baseline, candidate, allowContentChanges })`.

Use a baseline produced from the same test scenario. The gate compares recorded summaries and artifact metadata. The host owns how those records are generated, reviewed, and stored.

The demo runs actual workflows, summarizes their results, and creates CSV artifact manifests. It verifies the CLI's pass, difference, and invalid-input exit codes.

```sh
npm install @openverb/workflow-gate @openverb/workflows@0.1.0 @openverb/workflow-report@0.1.0 @openverb/artifacts@0.1.0 @openverb/artifact-manifest@0.1.0
node node_modules/@openverb/workflow-gate/examples/ci-gate.mjs
```
