const baseColumns = ["executionId", "verbId", "verbVersion", "timestamp", "status", "durationMs"];
const statuses = new Set(["ok", "denied", "error"]);

function quoted(value, field) {
  if (typeof value !== "string" || !value.trim() || value.length > 4096) {
    throw new TypeError("Invalid receipt field: " + field);
  }
  // Quoting alone does not prevent spreadsheet formula interpretation.
  const text = /^[\t\r\n]|^[\s\p{Cf}\p{Cc}]*[=+\-@＝＋－＠]/u.test(value) ? "'" + value : value;
  return '"' + text.replaceAll('"', '""') + '"';
}

/** Export the caller's selected receipts. The host is responsible for access control. */
export function exportReceiptsCsv(receipts, { includeIdentities = false } = {}) {
  if (!Array.isArray(receipts) || receipts.length > 1000) throw new TypeError("Provide up to 1000 receipts.");
  if (typeof includeIdentities !== "boolean") throw new TypeError("includeIdentities must be boolean.");
  const columns = includeIdentities ? [...baseColumns, "actorId", "tenantId"] : baseColumns;
  const rows = Array.from(receipts, receipt => {
    if (!statuses.has(receipt?.status) || !Number.isSafeInteger(receipt.durationMs) || receipt.durationMs < 0) {
      throw new TypeError("Expected receipt status and a nonnegative integer duration.");
    }
    return columns.map(field => field === "durationMs" ? String(receipt[field]) : quoted(receipt[field], field)).join(",");
  });
  return [columns.join(","), ...rows].join("\r\n") + "\r\n";
}
