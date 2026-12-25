import assert from "node:assert/strict";
import test from "node:test";
import { exportReceiptsCsv } from "@openverb/receipt-export";

const receipt = { executionId: "id-1", verbId: "order.read", verbVersion: "0.1.0",
  timestamp: "2026-01-01T00:00:00.000Z", status: "ok", durationMs: 0,
  actorId: "  =2+2", tenantId: 'shop, "east"', args: { value: "private-fixture" } };

test("quotes CSV and leaves identity fields and execution data out by default", () => {
  const csv = exportReceiptsCsv([receipt]);
  assert.match(csv, /^executionId,verbId,verbVersion,timestamp,status,durationMs\r\n/);
  assert.match(csv, /"ok",0\r\n$/);
  assert.doesNotMatch(csv, /shop|actorId|private-fixture/);
  const identified = exportReceiptsCsv([receipt], { includeIdentities: true });
  assert.match(identified, /"'  =2\+2","shop, ""east"""\r\n$/);
});

test("exports an empty header and rejects malformed inputs", () => {
  assert.equal(exportReceiptsCsv([]), "executionId,verbId,verbVersion,timestamp,status,durationMs\r\n");
  assert.throws(() => exportReceiptsCsv([{ ...receipt, durationMs: -1 }]), /duration/);
  assert.throws(() => exportReceiptsCsv([{ ...receipt, verbId: "" }]), /verbId/);
  assert.throws(() => exportReceiptsCsv(Array(1001)), /1000/);
});
