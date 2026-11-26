import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import openapiTS, { astToString } from "openapi-typescript";

const source = new URL("../../../docs/contracts/openapi.json", import.meta.url);
const schema = new URL(
  "../../../docs/contracts/schemas/domain.schema.json",
  import.meta.url,
);
const destination = new URL("../../src/lib/generated/", import.meta.url);
await mkdir(destination, { recursive: true });
const bytes = await readFile(source);
const domain = await readFile(schema);
const ast = await openapiTS(source);
await writeFile(new URL("api.ts", destination), astToString(ast));
const all = JSON.parse(domain.toString());
const names = new Set([
  "RunEvent",
  "SessionView",
  "AccessProject",
  "AccessProjectPage",
  "ProjectProvisioningReceipt",
  "ModelConnection",
]);
const pending = [...names];
while (pending.length) {
  const name = pending.pop();
  const visit = (value) => {
    if (value === null || typeof value !== "object") return;
    if (typeof value.$ref === "string" && value.$ref.startsWith("#/$defs/")) {
      const referenced = value.$ref.slice(8);
      if (!names.has(referenced)) {
        names.add(referenced);
        pending.push(referenced);
      }
    }
    for (const child of Object.values(value)) visit(child);
  };
  if (!all.$defs[name]) throw new Error("Missing canonical definition");
  visit(all.$defs[name]);
}
await writeFile(
  new URL("runtime.schema.json", destination),
  JSON.stringify(
    {
      $schema: all.$schema,
      $defs: Object.fromEntries(
        [...names].sort().map((name) => [name, all.$defs[name]]),
      ),
    },
    null,
    2,
  ) + "\n",
);
const sha = (value) => createHash("sha256").update(value).digest("hex");
await writeFile(
  new URL("identity.json", destination),
  JSON.stringify(
    {
      openapi_sha256: sha(bytes),
      domain_schema_sha256: sha(domain),
      generator: "openapi-typescript@7.13.0",
      generator_typescript: "5.9.3",
    },
    null,
    2,
  ) + "\n",
);
