import assert from "node:assert/strict";
import { DOMParser } from "@xmldom/xmldom";
import { createDesignRuntime, loadDesignVerbs } from "@openverb/design";

const artboards = [{
  id: "review", title: "Project review card",
  svg: `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
    width="480" height="200" viewBox="0 0 480 200">
    <rect id="background" width="480" height="200" fill="#e7eef4"/>
    <text id="heading" x="32" y="75" fill="#242e3b"><tspan id="project">Project</tspan></text>
    <image id="badge" x="32" y="115" width="40" height="40" xlink:href="original.png"/>
  </svg>`,
}];
const assets = { badge: {
  mimeType: "image/png",
  bytes: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGOUyAtnYGBgYgADAApHAOH1urgVAAAAAElFTkSuQmCC", "base64"),
} };
const policy = async (verb, actor) => verb.id !== "component.set_property" || actor.id === "designer"
  ? { decision: "allow", reasons: [] }
  : { decision: "deny", code: "EDIT_DENIED", message: "Designer required.", reasons: [] };
const receipts = [];
const runtime = createDesignRuntime({ artboards, assets, policy, onReceipt: (receipt) => receipts.push(receipt) });
const request = (verbId, args, id = "designer") => ({
  verbId, args, actor: { id, type: "user" }, context: { tenantId: "fixture" },
});
const execute = (verb, args, actor) => runtime.execute(request(verb, args, actor));
const covered = new Set();

async function success(verb, args) {
  const response = await execute(verb, args);
  assert.equal(response.ok, true, response.error);
  assert.equal(response.receipt.status, "ok");
  assert.equal(response.receipt.verbId, verb);
  covered.add(verb);
  return response.result;
}

assert.deepEqual(await success("canvas.list_artboards", {}), { artboards: [{
  artboard_id: "review", title: "Project review card", layers: [
    { layer_id: "background", kind: "rect" }, { layer_id: "heading", kind: "text" },
    { layer_id: "project", kind: "tspan" }, { layer_id: "badge", kind: "image" },
  ],
}] });
const board = { artboard_id: "review" };
assert.deepEqual(await success("layer.inspect", { ...board, layer_id: "project" }), {
  layer_id: "project", kind: "tspan", editable: ["text", "fill", "stroke"], properties: { text: "Project" },
});

const edits = [
  { layer_id: "project", property: "text", value: "Bridge & Rail <Review>" },
  { layer_id: "background", property: "fill", value: "#f4dfb6" },
  { layer_id: "badge", property: "image", value: "badge" },
];
const denied = await execute("component.set_property", { ...board, ...edits[0] }, "viewer");
assert.equal(denied.denied, true);
assert.equal(denied.receipt.status, "denied");
assert.equal((await success("layer.inspect", { ...board, layer_id: "project" })).properties.text, "Project");
for (const edit of edits) {
  assert.deepEqual(await success("component.set_property", { ...board, ...edit }), { ...board, ...edit });
}
for (const edit of [
  { layer_id: "heading", property: "text", value: "Would remove the child span" },
  { layer_id: "background", property: "fill", value: "invalid" },
  { layer_id: "badge", property: "image", value: "missing" },
  { layer_id: "project", property: "text", value: "\u0000" },
]) {
  assert.equal((await execute("component.set_property", { ...board, ...edit })).ok, false,
    `expected a rejected ${edit.property} edit on ${edit.layer_id}`);
}
assert.deepEqual((await success("layer.inspect", { ...board, layer_id: "badge" })).properties, { image: "badge" });
const output = await success("artboard.export", board);
assert.equal(output.content_type, "image/svg+xml");
assert.equal(output.artboard_id, "review");
assert.match(output.svg, /Bridge &amp; Rail &lt;Review&gt;/);
const rendered = new DOMParser().parseFromString(output.svg, "image/svg+xml");
assert.equal(rendered.documentElement.getAttribute("viewBox"), "0 0 480 200");
assert.equal(rendered.getElementById("background").getAttribute("fill"), "#f4dfb6");
assert.equal(rendered.getElementById("heading").getAttribute("x"), "32");
assert.equal(rendered.getElementById("project").textContent, edits[0].value);
const image = rendered.getElementById("badge");
assert.equal(image.getAttribute("href"), `data:image/png;base64,${assets.badge.bytes.toString("base64")}`);
assert.equal(image.hasAttributeNS("http://www.w3.org/1999/xlink", "href"), false);
const independent = createDesignRuntime({ artboards, assets, policy });
const original = await independent.execute(request("layer.inspect", { ...board, layer_id: "project" }));
assert.equal(original.result.properties.text, "Project");
assert.throws(() => createDesignRuntime({ policy, artboards: [{
  id: "duplicate", title: "Invalid", svg: '<svg xmlns="http://www.w3.org/2000/svg"><rect id="a"/><rect id="a"/></svg>',
}] }), /Duplicate/);
assert.deepEqual(covered, new Set(loadDesignVerbs().map(({ id }) => id)));
assert.equal(new Set(receipts.map(({ executionId }) => executionId)).size, receipts.length);
console.log("Verified SVG variants, text escaping, image embedding, and OpenVerb policy receipts.");
