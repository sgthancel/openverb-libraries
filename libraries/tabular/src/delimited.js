const fieldLimit = 131072;

export function parseDelimited(text, delimiter) {
  const rows = [];
  let row = [];
  let field = "";
  let state = "start";

  function endField() {
    if (field.length > fieldLimit && [...field].length > fieldLimit) {
      throw new RangeError("Field exceeds the Tabular field limit.");
    }
    row.push(field);
    field = "";
    state = "start";
  }

  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (state === "quoted") {
      if (char !== '"') field += char;
      else if (text[i + 1] === '"') { field += '"'; i++; }
      else state = "closed";
      continue;
    }
    if (char === "\r" || char === "\n") {
      if (state !== "start" || row.length) endField();
      rows.push(row);
      row = [];
      if (char === "\r" && text[i + 1] === "\n") i++;
    } else if (char === delimiter) {
      endField();
    } else if (state === "closed") {
      throw new SyntaxError("Expected a delimiter or newline after a closing quote.");
    } else if (state === "start" && char === '"') {
      state = "quoted";
    } else {
      field += char;
      state = "plain";
    }
  }
  if (state === "quoted") throw new SyntaxError("Unclosed quoted field.");
  if (state !== "start" || row.length) {
    endField();
    rows.push(row);
  }
  return rows;
}

export function writeCsv(header, rows) {
  return [header, ...rows].map(row => row.map(value => {
    const text = String(value);
    return /[",\r\n]/.test(text) || (row.length === 1 && text === "")
      ? '"' + text.replaceAll('"', '""') + '"' : text;
  }).join(",")).join("\r\n") + "\r\n";
}
