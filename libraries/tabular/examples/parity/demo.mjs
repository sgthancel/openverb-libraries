import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { ArtifactStore } from "@openverb/artifacts";
import { createDashboardRuntime } from "@openverb/dashboards";
import { TabularSession } from "@openverb/tabular";

const root = await mkdtemp(join(tmpdir(), "openverb-tabular-parity-"));
try {
  async function compare(name, bytes, delimiter, schema, counts) {
    const source = join(root, name + ".csv");
    const zipPath = join(root, name + ".zip");
    const session = new TabularSession(bytes, { delimiter });
    const exported = session.exportValidated(schema);
    await writeFile(source, bytes);
    await writeFile(zipPath, exported.zip);
    const python = process.env.OPENVERB_PYTHON ?? "python";
    const script = fileURLToPath(new URL("./compare.py", import.meta.url));
    const expected = JSON.parse(execFileSync(python, [script, source, zipPath, delimiter, JSON.stringify(schema)],
                                            { encoding: "utf8" }));
    assert.deepEqual(session.profile(), expected.profile);
    assert.deepEqual(session.validate(schema), expected.validation);
    assert.deepEqual([exported.accepted_count, exported.rejected_count], [expected.accepted, expected.rejected]);
    assert.deepEqual([expected.accepted, expected.rejected], counts);
  }

  const dashboard = createDashboardRuntime({
    views: [{
      id: "sales", title: "Sales", rows: [{ product: 'Mug, "blue"', total: 7000 }, { product: "Bowl", total: 1500 }],
      charts: [{ id: "total", title: "Total", groupBy: "product", aggregate: "sum", valueField: "total" }],
    }],
    policy: async () => ({ decision: "allow", reasons: [] }),
  });
  const response = await dashboard.execute({
    verbId: "view.export", args: { view_id: "sales", chart_id: "total" },
    actor: { id: "reviewer", type: "user" }, context: {},
  });
  assert.equal(response.ok, true);
  const directory = join(root, "artifacts");
  const receipt = await new ArtifactStore(directory).put(Buffer.from(response.result.csv), {
    mediaType: response.result.content_type, receipt: response.receipt,
  });
  const bytes = await new ArtifactStore(directory).read(JSON.parse(JSON.stringify(receipt)));
  await compare("dashboard", bytes, ",", {
    product: { type: "string", required: true }, total: { type: "integer", required: true },
  }, [2, 0]);

  const edge = '\uFEFFid\tamount\tactive\tdate\tnote\r\n' +
    '001\t12.50\ttrue\t2024-02-29\t"two\r\nlines"\r\n' +
    '002\t\tFALSE\t0001-01-01\t café\r' +
    'bad\tNaN\tyes\t2025-02-29\tbad\n' +
    '003\t1\r\n\r\n\t1\ttrue\t2026-01-01\tempty\r\n' +
    '004\t1e500\ttrue\t2000-02-29\t"quote ""here"""\r\n' +
    ('bad\t1\ttrue\t2026-01-01\t\r\n').repeat(101);
  await compare("edge", Buffer.from(edge), "\t", {
    id: { type: "integer", required: true }, amount: { type: "number", required: false },
    active: { type: "boolean", required: true }, date: { type: "date", required: true },
  }, [3, 105]);

  assert.throws(() => new TabularSession('id\n"unclosed'), /Unclosed/);
  assert.throws(() => new TabularSession('id\n"closed"suffix'), /closing quote/);
  assert.throws(() => new TabularSession("id,id\n1,2"), /unique/);
  assert.throws(() => new TabularSession(Uint8Array.of(0xff)), /UTF-8/i);
  console.log("Dashboard handoff and TSV edge cases matched Python for profiles, validation, and ZIP contents.");
} finally {
  await rm(root, { recursive: true, force: true });
}
