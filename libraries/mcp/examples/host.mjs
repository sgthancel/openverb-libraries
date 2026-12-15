import { createRuntime } from "@openverb/runtime";

// Fixture representing an exact, single-use review recorded by the host.
let approved = true;
let note = "Draft";
const fields = { text: { type: "string", minLength: 1 } };
const object = (properties) => ({
  type: "object", properties, required: Object.keys(properties), additionalProperties: false,
});
const verbs = ["note.read", "note.update", "note.internal"].map((id) => ({
  id, version: "0.1.0", summary: id, handler: id,
  visibility: id === "note.internal" ? "internal" : "public",
  inputSchema: object(id === "note.update" ? fields : {}),
  outputSchema: object(fields), effects: id === "note.update" ? ["note.write"] : [],
}));
const config = {
  verbs,
  policy: async (verb, actor, context) =>
    verb.id === "note.read" || (actor.id === "fixture-editor" && context.reviewMatches && approved)
      ? { decision: "allow", reasons: [] }
      : { decision: "deny", code: "REVIEW_REQUIRED", message: "Exact host review required.", reasons: [] },
  handlers: {
    "note.read": async () => ({ text: note }),
    "note.update": async (_, { text }) => {
      if (!approved) throw new Error("Review was already used.");
      approved = false;
      note = text;
      return { text };
    },
  },
};

export default {
  verbs, allowedVerbIds: ["note.read", "note.update"],
  actor: { id: "fixture-editor", type: "service" }, context: { tenantId: "demo" },
  runtime: {
    execute(request) {
      return createRuntime(config).execute({
        ...request,
        context: { ...request.context, reviewMatches: request.args.text === "Approved revision" },
      });
    },
  },
};
