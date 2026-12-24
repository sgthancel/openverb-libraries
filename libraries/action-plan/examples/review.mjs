import { readFileSync } from "node:fs";
import { createActionPlan } from "@openverb/action-plan";

const proposal = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(createActionPlan(proposal)));
