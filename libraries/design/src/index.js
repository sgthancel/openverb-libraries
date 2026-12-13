import { readFileSync } from "node:fs";
import { createRuntime } from "@openverb/runtime";
import { DOMParser, XMLSerializer } from "@xmldom/xmldom";

const manifest = new URL("../verbs.json", import.meta.url);
const SVG = "http://www.w3.org/2000/svg";
const XLINK = "http://www.w3.org/1999/xlink";
const TEXT = new Set(["text", "tspan"]);
const PAINT = new Set(["circle", "ellipse", "line", "path", "polygon", "polyline", "rect", ...TEXT]);
const COLOR = /^(?:none|#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8}))$/iu;
const PNG = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const JPEG = Buffer.from([255, 216, 255]);

export function loadDesignVerbs() {
  return JSON.parse(readFileSync(manifest, "utf8"));
}

function validId(value) {
  return typeof value === "string" && value.trim() !== "" && value.length <= 160;
}

function editable(element) {
  if (element.localName === "image") return ["image"];
  if (!PAINT.has(element.localName)) return [];
  const properties = ["fill", "stroke"];
  if (TEXT.has(element.localName) && !Array.from(element.childNodes).some((node) => node.nodeType === 1)) {
    properties.unshift("text");
  }
  return properties;
}

function artboardIndex(artboards) {
  if (!Array.isArray(artboards)) throw new TypeError("Expected an array of SVG artboards.");
  const index = new Map();
  const parser = new DOMParser({
    onError: (_level, message) => { throw new Error(message); },
  });
  for (const { id, title, svg } of artboards) {
    if (!validId(id) || index.has(id) || typeof title !== "string" || typeof svg !== "string") {
      throw new TypeError("Each artboard needs a unique ID, title, and SVG source.");
    }
    if (/<!DOCTYPE\b/i.test(svg)) throw new TypeError("SVG document type declarations are unsupported.");
    const document = parser.parseFromString(svg, "image/svg+xml");
    if (document.documentElement?.namespaceURI !== SVG || document.documentElement.localName !== "svg") {
      throw new TypeError("Expected an SVG document.");
    }
    const ids = new Set();
    const layers = new Map();
    for (const element of Array.from(document.getElementsByTagName("*"))) {
      if (!element.hasAttribute("id")) continue;
      const layerId = element.getAttribute("id");
      if (ids.has(layerId)) throw new TypeError(`Duplicate SVG layer ID: ${layerId}`);
      ids.add(layerId);
      if (element.namespaceURI === SVG && validId(layerId) && editable(element).length) {
        layers.set(layerId, element);
      }
    }
    index.set(id, { title, document, layers });
  }
  return index;
}

function imageIndex(assets) {
  const images = new Map();
  for (const [id, { mimeType, bytes }] of Object.entries(assets)) {
    const signature = mimeType === "image/png" ? PNG : mimeType === "image/jpeg" ? JPEG : null;
    if (!validId(id) || !signature || !(bytes instanceof Uint8Array) || bytes.length > 2_000_000) {
      throw new TypeError("Expected a host-provided PNG or JPEG asset of at most 2 MB.");
    }
    const content = Buffer.from(bytes);
    if (!content.subarray(0, signature.length).equals(signature)) {
      throw new TypeError("Image bytes do not match the declared format.");
    }
    images.set(id, `data:${mimeType};base64,${content.toString("base64")}`);
  }
  return images;
}

function update(element, property, value, assets) {
  if (!editable(element).includes(property)) throw new Error("This SVG layer does not support that property.");
  if (property === "text") {
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ud800-\udfff\ufffe\uffff]/u.test(value)) {
      throw new Error("Text contains a character outside the XML character set.");
    }
    element.textContent = value;
  } else if (property === "image") {
    const image = assets.get(value);
    if (!image) throw new Error("Unknown host-provided image asset.");
    element.removeAttributeNS(XLINK, "href");
    element.setAttribute("href", image);
  } else {
    if (!COLOR.test(value)) throw new Error("Use a hex color or none.");
    element.setAttribute(property, value);
  }
}

export function createDesignRuntime({ artboards, assets = {}, policy, onReceipt, onEvent }) {
  if (typeof policy !== "function") throw new TypeError("Expected a host OpenVerb policy function.");
  const index = artboardIndex(artboards);
  const images = imageIndex(assets);
  const imageIds = new Map([...images].map(([id, url]) => [url, id]));
  const selectedImages = new WeakMap();
  const serializer = new XMLSerializer();

  function artboard(id) {
    const board = index.get(id);
    if (!board) throw new Error("Unknown artboard.");
    return board;
  }

  function layer(boardId, layerId) {
    const element = artboard(boardId).layers.get(layerId);
    if (!element) throw new Error("Unknown editable layer.");
    return element;
  }

  const config = {
    verbs: loadDesignVerbs(), policy, onReceipt, onEvent,
    handlers: {
      "design/canvas.list_artboards": async () => ({
        artboards: [...index].map(([id, board]) => ({
          artboard_id: id, title: board.title,
          layers: [...board.layers].map(([layerId, element]) => ({ layer_id: layerId, kind: element.localName })),
        })),
      }),
      "design/layer.inspect": async (_context, { artboard_id, layer_id }) => {
        const element = layer(artboard_id, layer_id);
        const supported = editable(element);
        const properties = {};
        for (const property of supported) {
          if (property === "text") properties.text = element.textContent;
          else if (property === "image") {
            const href = element.getAttribute("href") ?? element.getAttributeNS(XLINK, "href");
            const id = selectedImages.get(element) ?? imageIds.get(href);
            if (id !== undefined) properties.image = id;
          } else if (element.hasAttribute(property)) properties[property] = element.getAttribute(property);
        }
        return { layer_id, kind: element.localName, editable: supported, properties };
      },
      "design/component.set_property": async (_context, { artboard_id, layer_id, property, value }) => {
        const element = layer(artboard_id, layer_id);
        update(element, property, value, images);
        if (property === "image") selectedImages.set(element, value);
        return { artboard_id, layer_id, property, value };
      },
      "design/artboard.export": async (_context, { artboard_id }) => ({
        artboard_id, content_type: "image/svg+xml",
        svg: serializer.serializeToString(artboard(artboard_id).document),
      }),
    },
  };
  return {
    introspect: loadDesignVerbs,
    // Isolate events and receipt IDs in the npm runtime beta.
    execute: (request) => createRuntime(config).execute(request),
  };
}
