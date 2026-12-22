import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";

const fixtures = JSON.parse(readFileSync(process.argv[2], "utf8"));
const policy = async (_verb, actor) => actor.id === "viewer"
  ? { decision: "deny", reasons: ["denied"], code: "DENIED", message: "Denied." }
  : { decision: "allow", reasons: ["allowed"] };
const responses = [];
for (const { name, expected, ...request } of fixtures.cases) {
  const runtime = createRuntime({
    verbs: fixtures.verbs, policy,
    handlers: {
      echo: async (_context, args) => args,
      fail: async () => { throw new Error("Fixture failure."); },
    },
  });
  const response = await runtime.execute(request);
  responses.push({ name, expected, receipt: response.receipt });
}
console.log(JSON.stringify(responses));
