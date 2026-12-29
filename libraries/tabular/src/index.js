import { zipSync } from "fflate";
import { parseDelimited, writeCsv } from "./delimited.js";

const types = ["boolean", "date", "integer", "number", "string"];
const blank = value => /^[\p{White_Space}\x1c-\x1f]*$/u.test(value);
const integer = /^[+-]?[0-9]+$(?![\s\S])/;
const decimal = /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$(?![\s\S])/;
const isoDate = /^(\d{4})-(\d{2})-(\d{2})$(?![\s\S])/;

function matches(value, type) {
  switch (type) {
    case "string": return true;
    case "integer": return integer.test(value);
    case "number": return decimal.test(value);
    case "boolean": return ["true", "false"].includes(value.toLowerCase());
    case "date": {
      const match = isoDate.exec(value);
      if (!match) return false;
      const [year, month, day] = match.slice(1).map(Number);
      const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
      const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
      return year > 0 && day > 0 && day <= days[month - 1];
    }
  }
}

const object = value => value !== null && typeof value === "object" &&
  [Object.prototype, null].includes(Object.getPrototypeOf(value));

export class TabularSession {
  #header;
  #rows;

  constructor(input, { delimiter = "," } = {}) {
    if (![",", "\t", ";", "|"].includes(delimiter)) throw new TypeError("Unsupported delimiter.");
    if (!(input instanceof Uint8Array) && typeof input !== "string") throw new TypeError("Expected UTF-8 bytes or text.");
    const text = typeof input === "string" ? input.replace(/^\uFEFF/, "")
      : new TextDecoder("utf-8", { fatal: true }).decode(input);
    const [header, ...rows] = parseDelimited(text, delimiter);
    if (!header?.length || header.some(blank)) throw new TypeError("Expected nonempty column names.");
    if (new Set(header).size !== header.length) throw new TypeError("Column names must be unique.");
    this.#header = header;
    this.#rows = rows;
  }

  profile() {
    const valid = this.#rows.filter(row => row.length === this.#header.length);
    const columns = this.#header.map((name, index) => {
      const values = valid.map(row => row[index]).filter(value => !blank(value));
      const distinct = [...new Set(values)];
      return { name, nonempty_count: values.length, blank_count: valid.length - values.length,
        distinct_count: distinct.length, matching_types: distinct.length
          ? types.filter(type => distinct.every(value => matches(value, type))) : [] };
    });
    return { columns, row_count: this.#rows.length, malformed_count: this.#rows.length - valid.length };
  }

  #partition(schema) {
    if (!object(schema) || !Object.keys(schema).length) throw new TypeError("Provide at least one column rule.");
    const rules = Object.entries(schema).map(([column, rule]) => {
      const index = this.#header.indexOf(column);
      if (index < 0) throw new TypeError("Unknown column: " + column);
      if (!object(rule) || Object.keys(rule).length !== 2 || !Object.hasOwn(rule, "type") ||
          !Object.hasOwn(rule, "required") || !types.includes(rule.type) || typeof rule.required !== "boolean") {
        throw new TypeError("Invalid rule for column: " + column);
      }
      return { column, index, ...rule };
    });
    const accepted = [];
    const rejected = [];
    for (const [index, values] of this.#rows.entries()) {
      const issues = [];
      if (values.length !== this.#header.length) {
        issues.push({ column: null, code: "row_width" });
      } else {
        for (const rule of rules) {
          const value = values[rule.index];
          if (blank(value)) {
            if (rule.required) issues.push({ column: rule.column, code: "required" });
          } else if (!matches(value, rule.type)) {
            issues.push({ column: rule.column, code: "type" });
          }
        }
      }
      if (issues.length) rejected.push({ row_number: index + 1, issues, values });
      else accepted.push(values);
    }
    return { accepted, rejected };
  }

  validate(schema) {
    const { accepted, rejected } = this.#partition(schema);
    return { row_count: this.#rows.length, accepted_count: accepted.length, rejected_count: rejected.length,
      issues: rejected.slice(0, 100).map(({ row_number, issues }) => ({ row_number, issues })),
      issues_truncated: rejected.length > 100 };
  }

  exportValidated(schema) {
    const { accepted, rejected } = this.#partition(schema);
    const encoder = new TextEncoder();
    const acceptedCsv = writeCsv(this.#header, accepted);
    const rejectedCsv = writeCsv(["row_number", "issues_json", "values_json"], rejected.map(row =>
      [row.row_number, JSON.stringify(row.issues), JSON.stringify(row.values)]));
    return { zip: zipSync({ "accepted.csv": encoder.encode(acceptedCsv), "rejected.csv": encoder.encode(rejectedCsv) }),
      accepted_count: accepted.length, rejected_count: rejected.length };
  }
}
