import { readFileSync } from "node:fs";
import { link, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, extname, join, resolve } from "node:path";
import { NodeIO } from "@gltf-transform/core";
import { createRuntime } from "@openverb/runtime";

const manifest = new URL("../verbs.json", import.meta.url);

export function loadSceneVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function at(items, index, name) {
  if (!Number.isInteger(index) || index < 0 || index >= items.length) {
    throw new RangeError("Invalid " + name + " index.");
  }
  return items[index];
}

export async function createSceneRuntime({ source, destination, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy.");
  if ([source, destination].some((path) => extname(path).toLowerCase() !== ".glb")) {
    throw new TypeError("Expected GLB source and destination paths.");
  }
  const output = resolve(destination);
  const io = new NodeIO();
  const input = await io.binaryToJSON(await readFile(source));
  if (input.json.extensionsUsed?.length || input.json.extensionsRequired?.length ||
      input.json.animations?.length) {
    throw new Error("Expected a static GLB scene using core glTF features.");
  }
  const document = await io.readJSON(input);
  const root = document.getRoot();
  const nodes = root.listNodes();
  const materials = root.listMaterials();
  const changed = new Set();

  const describe = (node, index) => ({
    index, name: node.getName(), translation: [...node.getTranslation()],
    rotation: [...node.getRotation()], scale: [...node.getScale()],
    primitives: (node.getMesh()?.listPrimitives() ?? []).map((primitive, index) => ({
      index, material: primitive.getMaterial() ? materials.indexOf(primitive.getMaterial()) : null,
    })),
  });

  const config = {
    verbs: loadSceneVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "3d/scene.list_objects": async () => ({
        objects: nodes.map(describe),
        materials: materials.map((material, index) => ({ index, name: material.getName() })),
      }),
      "3d/object.set_transform": async (_, { object, translation, rotation, scale }) => {
        const node = at(nodes, object, "object");
        if (![...translation, ...rotation, ...scale].every(Number.isFinite) ||
            Math.abs(Math.hypot(...rotation) - 1) > 1e-6) {
          throw new TypeError("Expected finite transform values and a unit rotation quaternion.");
        }
        node.setTranslation(translation).setRotation(rotation).setScale(scale);
        changed.add(object);
        return { object: describe(node, object) };
      },
      "3d/material.assign": async (_, { object, primitive, material }) => {
        const node = at(nodes, object, "object");
        const selected = at(materials, material, "material");
        let mesh = node.getMesh();
        if (!mesh) throw new Error("Selected object has no mesh.");
        const primitives = mesh.listPrimitives();
        at(primitives, primitive, "primitive");
        if (nodes.some((other) => other !== node && other.getMesh() === mesh)) {
          mesh = mesh.clone();
          for (const part of primitives) mesh.removePrimitive(part);
          for (const part of primitives) mesh.addPrimitive(part.clone());
          node.setMesh(mesh);
        }
        mesh.listPrimitives()[primitive].setMaterial(selected);
        changed.add(object);
        return { object, primitive, material };
      },
      "3d/scene.export": async () => {
        const changedObjects = [...changed].sort((a, b) => a - b);
        const bytes = await io.writeBinary(document);
        const temp = await mkdtemp(join(dirname(output), ".openverb-scene-"));
        try {
          const candidate = join(temp, "scene.glb");
          await writeFile(candidate, bytes);
          await link(candidate, output);
          return { format: "glb", changedObjects };
        } finally {
          await rm(temp, { recursive: true, force: true });
        }
      },
    },
  };
  return { introspect: loadSceneVerbs, execute: (request) => createRuntime(config).execute(request) };
}
