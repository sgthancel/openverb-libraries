import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Document, NodeIO } from "@gltf-transform/core";
import { createSceneRuntime } from "@openverb/3d";

const temp = mkdtempSync(join(tmpdir(), "openverb-scene-demo-"));
try {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const vertices = doc.createAccessor().setType("VEC3").setBuffer(buffer)
    .setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]));
  const red = doc.createMaterial("Red").setBaseColorFactor([1, 0, 0, 1]);
  const blue = doc.createMaterial("Blue").setBaseColorFactor([0, 0, 1, 1]);
  const primitive = doc.createPrimitive().setAttribute("POSITION", vertices).setMaterial(red);
  const mesh = doc.createMesh().addPrimitive(primitive);
  const first = doc.createNode("First").setMesh(mesh);
  const second = doc.createNode("Second").setMesh(mesh);
  doc.createScene().addChild(first).addChild(second);
  const source = join(temp, "source.glb");
  const destination = join(temp, "edited.glb");
  const io = new NodeIO();
  await io.write(source, doc);
  const original = readFileSync(source);
  const runtime = await createSceneRuntime({
    source, destination,
    policy: async (verb, actor) => !verb.effects.length || actor.id === "editor"
      ? { decision: "allow", reasons: [] }
      : { decision: "deny", code: "EDITOR_REQUIRED", message: "Editor required.", reasons: [] },
  });
  const execute = (verbId, args = {}, id = "editor") => runtime.execute({
    verbId, args, actor: { type: "user", id }, context: { tenantId: "fixture" },
  });
  const covered = new Set();
  async function ok(verb, args) {
    const response = await execute(verb, args);
    assert.equal(response.ok, true, JSON.stringify(response));
    assert.equal(response.receipt.status, "ok");
    assert.equal(response.receipt.verbId, verb);
    covered.add(verb);
    return response.result;
  }

  const inventory = await ok("scene.list_objects");
  assert.deepEqual(inventory.objects.map(({ name }) => name), ["First", "Second"]);
  assert.deepEqual(inventory.objects[0].primitives, [{ index: 0, material: 0 }]);
  const edit = { object: 0, translation: [1, 2, 3], rotation: [0, 0, 0, 1], scale: [2, 2, 2] };
  assert.equal((await execute("object.set_transform", edit, "viewer")).denied, true);
  assert.equal((await execute("object.set_transform", { ...edit, rotation: [0, 0, 0, 0] })).ok, false);
  assert.deepEqual((await ok("object.set_transform", edit)).object.translation, [1, 2, 3]);
  const material = inventory.materials.find(({ name }) => name === blue.getName()).index;
  assert.equal((await execute("material.assign", { object: 0, primitive: 2, material })).ok, false);
  await ok("material.assign", { object: 0, primitive: 0, material });
  assert.equal((await execute("scene.export", {}, "viewer")).denied, true);
  assert.deepEqual(await ok("scene.export"), { format: "glb", changedObjects: [0] });
  const exported = readFileSync(destination);
  assert.equal((await execute("scene.export")).ok, false);
  assert.deepEqual(readFileSync(destination), exported);
  assert.deepEqual(readFileSync(source), original);
  const result = await io.readBinary(exported);
  const [updated, untouched] = result.getRoot().listNodes();
  assert.deepEqual(updated.getTranslation(), [1, 2, 3]);
  assert.deepEqual(updated.getScale(), [2, 2, 2]);
  assert.deepEqual(untouched.getTranslation(), [0, 0, 0]);
  assert.equal(updated.getMesh().listPrimitives()[0].getMaterial().getName(), "Blue");
  assert.equal(untouched.getMesh().listPrimitives()[0].getMaterial().getName(), "Red");
  assert.deepEqual(covered, new Set(runtime.introspect().map(({ id }) => id)));
  console.log("Verified transform and material changes, shared mesh isolation, GLB export, and policy receipts.");
} finally {
  rmSync(temp, { recursive: true, force: true });
}
