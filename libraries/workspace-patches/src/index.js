import { randomUUID } from "node:crypto";
import { linkSync, lstatSync, readFileSync, realpathSync, unlinkSync } from "node:fs";
import { join } from "node:path";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);

export function loadWorkspacePatchVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function stat(path) {
  try {
    return lstatSync(path, { bigint: true });
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return null;
  }
}

function key(path) {
  return path.normalize("NFC").toLowerCase();
}

function workspacePath(root, relativePath) {
  const parts = relativePath.split("/");
  if (parts.some((part) => !part || part === "." || part === ".." ||
      /[<>:"\\|?*\p{Cc}]|[. ]$/u.test(part) ||
      /^(?:CON|PRN|AUX|NUL|(?:COM|LPT)[0-9¹²³])(?:\.|$)/i.test(part))) {
    throw new Error("Use workspace-relative paths with portable file names.");
  }

  let directory = root;
  for (const part of parts.slice(0, -1)) {
    directory = join(directory, part);
    if (!stat(directory)?.isDirectory() || realpathSync(directory) !== directory) {
      throw new Error("Parent directories must already exist inside the workspace without aliases or links.");
    }
  }
  return join(directory, parts.at(-1));
}

function mark(file) {
  return [file.dev, file.ino, file.size, file.mtimeNs].join(":");
}

export function createWorkspacePatchRuntime({ root, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy.");
  root = realpathSync(root);
  if (!stat(root)?.isDirectory()) throw new Error("Expected a workspace directory.");
  let pending;
  let lastApplied;

  function inspect(moves) {
    if (!stat(root)?.isDirectory() || realpathSync(root) !== root) {
      throw new Error("The workspace directory is no longer available.");
    }
    const used = new Set();
    return moves.map(({ from, to }) => {
      const source = workspacePath(root, from);
      const target = workspacePath(root, to);
      for (const path of [from, to]) {
        if (used.has(key(path))) throw new Error("Move paths collide or form a dependent move.");
        used.add(key(path));
      }
      const file = stat(source);
      if (!file?.isFile() || realpathSync(source) !== source) throw new Error("Source must be a regular workspace file: " + from);
      if (stat(target)) throw new Error("Destination already exists: " + to);
      return { from, to, source, target, fingerprint: mark(file) };
    });
  }

  function run(plan) {
    const current = inspect(plan);
    if (current.some((move, index) => move.fingerprint !== plan[index].fingerprint)) {
      throw new Error("A reviewed source changed. Review the workspace again.");
    }

    const completed = [];
    let failure = null;
    for (const { from, to, source, target, fingerprint } of current) {
      let linked = false;
      try {
        linkSync(source, target);
        linked = true;
        unlinkSync(source);
        completed.push({ from, to, fingerprint });
      } catch (error) {
        failure = { from, to, code: error.code ?? "MOVE_FAILED", recoveryRequired: false };
        if (linked) {
          try {
            unlinkSync(target);
          } catch {
            failure.recoveryRequired = true;
          }
        }
        break;
      }
    }
    return { completed, failure };
  }

  const publicMoves = (moves) => moves.map(({ from, to }) => ({ from, to }));
  const config = { verbs: loadWorkspacePatchVerbs(), policy, onReceipt, onEvent };
  return {
    introspect: loadWorkspacePatchVerbs,
    execute(request, { approvedId } = {}) {
      return createRuntime({
        ...config,
        handlers: {
          "workspace-patches/patch.preview": async (_context, { moves }) => {
            pending = { id: randomUUID(), moves: inspect(moves) };
            return { id: pending.id, moves: publicMoves(pending.moves) };
          },
          "workspace-patches/patch.apply": async (_context, { id }) => {
            if (pending?.id !== id || approvedId !== id) throw new Error("Exact host approval is required for the current preview.");
            const plan = pending;
            pending = undefined;
            const { completed, failure } = run(plan.moves);
            if (completed.length) {
              lastApplied = {
                id: randomUUID(),
                moves: completed.slice().reverse().map(({ from, to, fingerprint }) => ({
                  from: to, to: from, fingerprint,
                })),
              };
            }
            return {
              completed: publicMoves(completed), failure,
              undo: completed.length ? { id: lastApplied.id, moves: publicMoves(lastApplied.moves) } : null,
            };
          },
          "workspace-patches/patch.undo": async (_context, { id }) => {
            if (lastApplied?.id !== id || approvedId !== id) throw new Error("Exact host approval is required for this undo.");
            const { completed, failure } = run(lastApplied.moves);
            lastApplied.moves = lastApplied.moves.slice(completed.length);
            const remaining = publicMoves(lastApplied.moves);
            if (!remaining.length) lastApplied = undefined;
            return { completed: publicMoves(completed), remaining, failure };
          },
        },
      }).execute(request);
    },
  };
}
