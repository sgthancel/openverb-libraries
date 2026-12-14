import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createWorkspacePatchRuntime } from "@openverb/workspace-patches";

const root = mkdtempSync(join(tmpdir(), "workspace-patches-"));
try {
  const file = (path) => join(root, path);
  mkdirSync(file("organized"));
  writeFileSync(file("notes.txt"), "notes");
  writeFileSync(file("estimate.txt"), "estimate");
  const runtime = createWorkspacePatchRuntime({
    root,
    policy: async (verb, actor) => verb.effects.length && actor.id !== "editor"
      ? { decision: "deny", code: "EDITOR_REQUIRED", message: "Editor required.", reasons: [] }
      : { decision: "allow", reasons: [] },
  });
  const call = (verbId, args, approvedId, id = "editor") => runtime.execute({
    verbId, args, actor: { id, type: "user" }, context: { tenantId: "fixture" },
  }, { approvedId });
  async function success(verb, args, approvedId) {
    const response = await call(verb, args, approvedId);
    assert.equal(response.ok, true, JSON.stringify(response));
    assert.equal(response.receipt.status, "ok");
    return response.result;
  }

  const moves = [
    { from: "notes.txt", to: "organized/meeting-notes.txt" },
    { from: "estimate.txt", to: "organized/estimate.txt" },
  ];
  for (const to of ["estimate.txt", "../outside.txt", "organized/CON.txt", "missing/out.txt"]) {
    assert.equal((await call("patch.preview", { moves: [{ from: "notes.txt", to }] })).ok, false);
  }
  const alias = file("alias");
  symlinkSync(file("organized"), alias, process.platform === "win32" ? "junction" : "dir");
  assert.equal((await call("patch.preview", { moves: [{ from: "notes.txt", to: "alias/out.txt" }] })).ok, false);

  const stale = await success("patch.preview", { moves });
  writeFileSync(file("estimate.txt"), "revised estimate");
  assert.equal((await call("patch.apply", { id: stale.id }, stale.id)).ok, false);
  assert.ok(existsSync(file("notes.txt")));
  assert.ok(!existsSync(file(moves[0].to)));

  const preview = await success("patch.preview", { moves });
  assert.deepEqual(preview.moves, moves);
  assert.equal((await call("patch.apply", { id: preview.id })).ok, false);
  assert.equal((await call("patch.apply", { id: preview.id }, preview.id, "viewer")).denied, true);
  const applied = await success("patch.apply", { id: preview.id }, preview.id);
  assert.deepEqual(applied.completed, moves);
  assert.equal(applied.failure, null);
  assert.equal(readFileSync(file(moves[0].to), "utf8"), "notes");
  assert.ok(!existsSync(file("notes.txt")));
  assert.equal((await call("patch.apply", { id: preview.id }, preview.id)).ok, false);

  const { id } = applied.undo;
  assert.equal((await call("patch.undo", { id })).ok, false);
  writeFileSync(file("notes.txt"), "new file");
  assert.equal((await call("patch.undo", { id }, id)).ok, false);
  assert.equal(readFileSync(file("notes.txt"), "utf8"), "new file");
  rmSync(file("notes.txt"));
  const undone = await success("patch.undo", { id }, id);
  assert.deepEqual(undone.completed, applied.undo.moves);
  assert.deepEqual(undone.remaining, []);
  assert.equal(readFileSync(file("notes.txt"), "utf8"), "notes");
  assert.equal(readFileSync(file("estimate.txt"), "utf8"), "revised estimate");
  assert.ok(!existsSync(file(moves[0].to)));
  console.log("Verified reviewed moves, undo, collisions, workspace scope, stale previews, and policy receipts.");
} finally {
  rmSync(root, { recursive: true, force: true });
}
