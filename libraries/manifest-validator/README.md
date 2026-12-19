# OpenVerb Manifest Validator

Validate OpenVerb JavaScript runtime definitions and Python library manifests before publication, and compare two versions of a declared contract.

```js
import { validateManifest, compareManifests } from "@openverb/manifest-validator";

const report = validateManifest(manifest);
if (!report.valid) console.error(report.issues);

const changes = compareManifests(previousManifest, currentManifest);
console.log(changes.status, changes.changes);
```

## Validation

Accepts a runtime definition, an array of runtime definitions, or a Python library manifest containing namespace, version, and verbs. Validation reports structured issues with JSON Pointer paths, codes, and messages. The runtime definition checks follow the published OpenVerb runtime's required fields and use AJV with matching compilation settings for JSON Schemas. Duplicate runtime IDs are rejected even across versions because execution resolves by ID. Python checks follow the library manifest conventions for dotted names, typed parameters, required flags, and return fields.

## Comparing contracts

The comparator matches verbs by ID or Python name and returns changes with a severity, code, verb ID, and relative JSON Pointer path.

| Status | Meaning |
| --- | --- |
| compatible | No breaking or review-required declared changes were detected. |
| review | A schema, effect, type, return field or other contract detail changed and needs review. |
| breaking | A verb or Python parameter/return was removed, a Python input became required, or public runtime visibility was reduced. |

Adding a verb or optional Python parameter is treated as a compatible declared change. Arbitrary JSON Schema changes are reported for review because compatibility cannot generally be inferred from structural equality or field names. Description, category and version-only edits are ignored. This utility accepts empty draft manifests and does not infer handler coverage or guarantee runtime implementation behavior. Continue running the package's execution demos and conformance checks.

Requires Node.js 22 or newer. The package uses AJV for schema checks. The example exercises the published `@openverb/diagrams@0.1.0` package and its OpenVerb runtime.

```sh
npm install @openverb/manifest-validator
```
