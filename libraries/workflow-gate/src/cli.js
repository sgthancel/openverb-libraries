#!/usr/bin/env node
import { readFile } from "node:fs/promises";
import { checkWorkflowGate } from "./index.js";

try {
  const [baselinePath, candidatePath, ...allowed] = process.argv.slice(2);
  if (!baselinePath || !candidatePath) {
    throw new Error("Usage: openverb-workflow-gate baseline.json candidate.json [allowed-content-name ...]");
  }
  const [baseline, candidate] = await Promise.all([baselinePath, candidatePath].map(async path =>
    JSON.parse(await readFile(path, "utf8")),
  ));
  const result = checkWorkflowGate({ baseline, candidate, allowContentChanges: allowed });
  console.log(JSON.stringify(result, null, 2));
  process.exitCode = result.passed ? 0 : 1;
} catch (error) {
  console.error(error.message);
  process.exitCode = 2;
}
