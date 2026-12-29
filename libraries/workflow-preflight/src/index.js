import { parseOV } from "@openverb/format";
import { runWorkflow } from "@openverb/workflows";

function dependsOnResults(value) {
  if (typeof value === "string") {
    return Array.from(value.matchAll(/\$\{([^}]+)\}/g))
      .some(([, path]) => path.split(".")[0] !== "inputs");
  }
  return value !== null && typeof value === "object" && Object.values(value).some(dependsOnResults);
}

/** Validate using the real runner and a guard that captures requests before dispatch. */
export async function preflightWorkflow({ document, definitions, inputs = {}, availableLibraries = [] }) {
  let request;
  const runtime = {
    introspect: () => definitions,
    execute: async ({ verbId, args }) => {
      request = { verb: verbId, params: args };
      throw new Error("Preflight stops at dispatch.");
    },
  };
  const options = { runtime, inputs, availableLibraries, actor: { id: "preflight", type: "service" } };
  const steps = [];
  const diagnostics = [];
  let doc;
  try {
    doc = typeof document === "string" ? parseOV(document) : structuredClone(document);
    // The runner checks every declaration and forward reference before reaching any dispatch.
    await runWorkflow({ ...options, document: doc });
  } catch (error) {
    return { valid: false, steps, diagnostics: [{ message: error.message }] };
  }

  for (const [index, action] of doc.actions.entries()) {
    const step = { step: index + 1, verbId: action.verb };
    if (dependsOnResults(action.params) || dependsOnResults(action.condition)) {
      steps.push({ ...step, status: "deferred" });
      continue;
    }
    request = undefined;
    const report = await runWorkflow({ ...options, document: { ...doc, actions: [action] } });
    const outcome = report.steps[0];
    if (request) {
      steps.push({ ...step, status: "ready", action: request });
    } else if (outcome.status === "skipped") {
      steps.push({ ...step, status: "skipped" });
    } else {
      steps.push({ ...step, status: outcome.status });
      diagnostics.push({ ...step, message: outcome.error ?? "Step did not reach dispatch." });
    }
  }

  return { valid: diagnostics.length === 0, steps, diagnostics };
}
