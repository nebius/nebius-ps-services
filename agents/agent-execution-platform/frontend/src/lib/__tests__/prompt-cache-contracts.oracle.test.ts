/// <reference types="node" />
// @vitest-environment node
/**
 * Coordinator-owned W-01-C16 / PC-01 client contract oracle.
 *
 * Synthetic shape evidence only: no policy selection, authority, API, provider,
 * paid dispatch, accounting arithmetic or browser journey is qualified here.
 * Expected outcomes belong to the shared frozen corpus, not either validator.
 * Type assertions require the driver's TypeScript gate; Vitest runtime alone
 * does not check them. Generation checks run only on owned disposable copies,
 * with ordinary writable owned files. Node permissions are defense in depth,
 * never proof of behavior; product-owned read-only behavior is established
 * by exact diagnostics plus complete before/after metadata/content snapshots.
 */
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  chmodSync,
  constants,
  copyFileSync,
  cpSync,
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  readlinkSync,
  realpathSync,
  rmSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, relative } from "node:path";
import { execPath } from "node:process";
import { fileURLToPath } from "node:url";
import { describe, expect, expectTypeOf, it, vi } from "vitest";
// The generator intentionally has TypeScript 5.9.3, separate from app TS 7.0.2.
// Reuse its existing parser; no new dependency or application parser is added.
import generatorTS from "../../../tools/openapi/node_modules/typescript/lib/typescript.js";
import type { components } from "../generated/api";
import identity from "../generated/identity.json";
import runtimeSchema from "../generated/runtime.schema.json";

const DEFINITIONS = [
  "CacheWriteUsage",
  "ModelUsage",
  "PromptCacheCapabilities",
  "PromptCacheChoice",
  "PromptCacheOption",
  "PromptCacheOptionsView",
  "PromptCachePolicy",
  "ResolvedPromptCache",
  "ServiceModelBinding",
  "ServiceModelCacheAdmission",
] as const;
type CacheName = (typeof DEFINITIONS)[number];
type CacheTypes = Pick<components["schemas"], CacheName>;
type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
type ShapeCase = {
  id: string;
  definition: CacheName;
  value: Json;
  accepted: boolean;
};
type OptionalKeys<T> = {
  [K in keyof T]-?: Record<never, never> extends Pick<T, K> ? K : never;
}[keyof T];
type OptionalCacheFields = {
  [Name in CacheName]: OptionalKeys<CacheTypes[Name]>;
}[CacheName];

const PROJECT = fileURLToPath(new URL("../../../../", import.meta.url));
const FRONTEND = join(PROJECT, "frontend");
const CORPUS_PATH = join(PROJECT, "tests/fixtures/prompt_cache_contracts.json");
const FROZEN_CORPUS_SHA256 =
  "80650873639d44d187c31746c89fe64a052443337c45b70a738f8b35545bfa8e";
// Source pins bind the reviewed current composition; the original corpus stays frozen.
const FROZEN_OPENAPI_SHA256 =
  "1e3dafe518e4f03378074c2722e1ac17bda7ced799bc74e1e02464e215361633";
const FROZEN_DOMAIN_SHA256 =
  "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b";
const GENERATED = [
  "frontend/src/lib/generated/api.ts",
  "frontend/src/lib/generated/runtime.schema.json",
  "frontend/src/lib/generated/identity.json",
  "frontend/src/lib/generated/custom-role-permissions.json",
] as const;
const GENERATOR_INPUTS = [
  "frontend/tools/openapi/generate.mjs",
  "frontend/tools/openapi/package.json",
  "frontend/tools/openapi/package-lock.json",
  "frontend/package.json",
  "frontend/package-lock.json",
  "frontend/.prettierrc.json",
  "docs/contracts/openapi.json",
  "docs/contracts/schemas/domain.schema.json",
  "docs/contracts/human-access.json",
  ...GENERATED,
] as const;
const FOUNDATION_ROOTS = [
  "RunEvent",
  "SessionView",
  "AccessProject",
  "AccessProjectPage",
  "ProjectProvisioningReceipt",
  "ModelConnection",
] as const;

function sha256(bytes: Uint8Array | string): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function object(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value))
    throw new Error("Invalid independent oracle object");
  return value as Record<string, unknown>;
}

function readJson(path: string): unknown {
  return JSON.parse(readFileSync(path, "utf8"));
}

const corpusBytes = readFileSync(CORPUS_PATH);
const corpus = object(JSON.parse(corpusBytes.toString("utf8")));
if (
  corpus.schema !== "aep/prompt-cache-contract-corpus-v1" ||
  !Array.isArray(corpus.shape_cases) ||
  !Array.isArray(corpus.definitions) ||
  typeof corpus.proof_boundary !== "string"
)
  throw new Error("Missing independent prompt-cache corpus inventory");
const shapeCases: ShapeCase[] = corpus.shape_cases.map((entry) => {
  const row = object(entry);
  if (
    typeof row.id !== "string" ||
    !row.id.startsWith("shape.") ||
    !DEFINITIONS.includes(row.definition as CacheName) ||
    typeof row.accepted !== "boolean" ||
    !Object.hasOwn(row, "value") ||
    Object.keys(row).sort().join(",") !== "accepted,definition,id,value"
  )
    throw new Error("Invalid independent prompt-cache case");
  return row as ShapeCase;
});

function positive(name: CacheName): Json {
  const row = shapeCases.find(
    (entry) => entry.id === `shape.${name}.valid` && entry.accepted,
  );
  if (!row) throw new Error("Missing mandatory positive control");
  return structuredClone(row.value);
}

function deepFreeze(value: Json): Json {
  if (value !== null && typeof value === "object") {
    for (const child of Object.values(value)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

function expectDetached(actual: unknown, original: Json): void {
  expect(actual).toStrictEqual(original);
  if (original !== null && typeof original === "object") {
    expect(actual).not.toBe(original);
    const returned = actual as Record<string, unknown>;
    for (const [key, child] of Object.entries(original))
      expectDetached(returned[key], child);
  }
}

async function resolveValidator() {
  // Keep missing producer resolution in the test call, not test collection.
  // The namespace annotation preserves the actual exported generic signature;
  // no wrapper or cast substitutes the oracle's own signature for the product.
  const modulePath = "../prompt-cache-contracts";
  const owner: typeof import("../prompt-cache-contracts") = await import(
    /* @vite-ignore */ modulePath
  );
  expect(typeof owner.validateCacheContract, "missing validator export").toBe(
    "function",
  );
  return owner.validateCacheContract;
}

function rejected(
  validateCacheContract: typeof import("../prompt-cache-contracts").validateCacheContract,
  name: unknown,
  value: unknown,
): Error {
  let failure: unknown;
  try {
    Reflect.apply(validateCacheContract, undefined, [name, value]);
  } catch (error: unknown) {
    failure = error;
  }
  expect(failure).toBeInstanceOf(Error);
  if (!(failure instanceof Error))
    throw new Error("Expected bounded rejection");
  expect(failure.message.length).toBeGreaterThan(0);
  expect(failure.message.length).toBeLessThanOrEqual(160);
  return failure;
}

function referenceClosure(
  definitions: Record<string, unknown>,
  roots: readonly string[],
): string[] {
  const reached = new Set<string>();
  const visit = (value: unknown): void => {
    if (value === null || typeof value !== "object") return;
    if (Array.isArray(value)) {
      value.forEach(visit);
      return;
    }
    const row = object(value);
    if (Object.hasOwn(row, "$ref")) {
      expect(typeof row.$ref).toBe("string");
      expect(row.$ref).toMatch(/^#\/\$defs\/[A-Za-z][A-Za-z0-9]*$/);
      const name = String(row.$ref).slice(8);
      if (!reached.has(name)) {
        expect(Object.hasOwn(definitions, name)).toBe(true);
        reached.add(name);
        visit(definitions[name]);
      }
    }
    Object.values(row).forEach(visit);
  };
  for (const name of roots) {
    expect(Object.hasOwn(definitions, name)).toBe(true);
    reached.add(name);
    visit(definitions[name]);
  }
  return [...reached].sort();
}

function fixtureSnapshot(root: string): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  const visit = (path: string): void => {
    const info = lstatSync(path, { bigint: true });
    const name = relative(root, path) || ".";
    const metadata = {
      mode: String(info.mode),
      inode: String(info.ino),
      size: String(info.size),
      modified: String(info.mtimeNs),
      changed: String(info.ctimeNs),
    };
    if (info.isSymbolicLink()) {
      result[name] = { ...metadata, target: readlinkSync(path) };
    } else if (info.isDirectory()) {
      result[name] = metadata;
      for (const entry of readdirSync(path).sort()) visit(join(path, entry));
    } else if (info.isFile()) {
      result[name] = { ...metadata, digest: sha256(readFileSync(path)) };
    } else throw new Error("Undeclared generator fixture file type");
  };
  visit(root);
  return result;
}

function withGeneratorFixture(check: (root: string) => void): void {
  const root = mkdtempSync(join(tmpdir(), "aep-pc20-generator-"));
  chmodSync(root, 0o700);
  const identity = statSync(root, { bigint: true });
  const realRoot = realpathSync(root);
  try {
    for (const file of GENERATOR_INPUTS) {
      const destination = join(root, file);
      mkdirSync(dirname(destination), { recursive: true, mode: 0o700 });
      copyFileSync(join(PROJECT, file), destination);
      chmodSync(destination, 0o600);
    }
    for (const directory of [
      "frontend/node_modules",
      "frontend/tools/openapi/node_modules",
    ]) {
      const dependencyRoot = realpathSync(join(PROJECT, directory));
      expect(statSync(dependencyRoot).isDirectory()).toBe(true);
      const destination = join(root, directory);
      cpSync(dependencyRoot, destination, {
        recursive: true,
        dereference: true,
        mode: constants.COPYFILE_FICLONE,
      });
    }
    // Copies include dependencies so ordinary writes cannot follow a fixture
    // symlink into the original installation. Every relevant file is writable.
    const makeWritable = (path: string): void => {
      const info = lstatSync(path);
      if (info.isDirectory()) {
        chmodSync(path, 0o700);
        for (const name of readdirSync(path)) makeWritable(join(path, name));
      } else if (info.isFile()) chmodSync(path, 0o600);
      else throw new Error("Generator copy contains a non-regular entry");
    };
    makeWritable(root);
    // Prove the child has ordinary write access before freezing the trial.
    // This setup probe runs no generator code and cleans its own sentinel.
    const probe = generatorProcess(root, [
      "--input-type=module",
      "--eval",
      'import {writeFileSync,readFileSync,unlinkSync} from "node:fs";' +
        'import {join} from "node:path";' +
        'const p=join(process.cwd(),".pc20-write-probe");' +
        'writeFileSync(p,"owned-copy-writable",{flag:"wx",mode:0o600});' +
        'if(readFileSync(p,"utf8")!=="owned-copy-writable")throw Error("probe");' +
        'unlinkSync(p);process.stdout.write("owned-copy-writable\\n");',
    ]);
    expect(probe.status, "owned copy must be writable by the child").toBe(0);
    expect(probe.stdout === "owned-copy-writable\n", "write probe result").toBe(
      true,
    );
    expect(probe.stderr === "", "write probe must have no diagnostics").toBe(
      true,
    );
    expect(existsSync(join(root, "frontend/.pc20-write-probe"))).toBe(false);
    check(root);
  } finally {
    // Only this test's exact mkdtemp directory. Cleanup failure fails the test.
    expect(realpathSync(root)).toBe(realRoot);
    expect(dirname(realRoot)).toBe(realpathSync(tmpdir()));
    const current = lstatSync(root, { bigint: true });
    expect(current.isSymbolicLink()).toBe(false);
    expect([current.dev, current.ino]).toEqual([identity.dev, identity.ino]);
    rmSync(realRoot, { recursive: true, force: false });
    expect(existsSync(realRoot)).toBe(false);
  }
}

function generatorProcess(root: string, arguments_: string[]) {
  const ownedRoot = realpathSync(root);
  const result = spawnSync(
    execPath,
    [
      "--permission",
      `--allow-fs-read=${ownedRoot}`,
      // Writes to every criterion-relevant disposable file are permitted.
      // A buggy rewrite is observed by snapshots, never blocked into a PASS.
      `--allow-fs-write=${ownedRoot}`,
      ...arguments_,
    ],
    {
      cwd: join(ownedRoot, "frontend"),
      // No credential/proxy/NODE_OPTIONS inheritance, shell or package install.
      env: { NODE_ENV: "test" },
      encoding: "utf8",
      maxBuffer: 64 * 1024,
    },
  );
  expect(result.error === undefined, "generator child process failed").toBe(
    true,
  );
  expect(result.signal, "generator child process was interrupted").toBeNull();
  expect(
    result.status,
    "generator child did not return an exit code",
  ).not.toBeNull();
  return result;
}

function generatorCheck(
  root: string,
  mismatched: readonly string[] = [],
): void {
  const result = generatorProcess(root, [
    join(realpathSync(root), "frontend/tools/openapi/generate.mjs"),
    "--check",
  ]);
  const expected = {
    status: mismatched.length ? "stale" : "current",
    mismatched: [...mismatched].sort(),
  };
  // Only a declared comparison result qualifies. An import failure, denied
  // outside write, network error or arbitrary nonzero exit is a tooling error.
  expect(result.status).toBe(mismatched.length ? 1 : 0);
  expect(result.stderr === "", "generator check must have no diagnostics").toBe(
    true,
  );
  expect(
    result.stdout === JSON.stringify(expected) + "\n",
    "exact generator comparison result",
  ).toBe(true);
}

function declaredPaths(apiSource: string): string[] {
  const parsed = generatorTS.createSourceFile(
    "api.ts",
    apiSource,
    generatorTS.ScriptTarget.Latest,
    true,
    generatorTS.ScriptKind.TS,
  );
  const interfaces = parsed.statements.filter(
    (node): node is generatorTS.InterfaceDeclaration =>
      generatorTS.isInterfaceDeclaration(node) && node.name.text === "paths",
  );
  expect(interfaces).toHaveLength(1);
  const declaration = interfaces[0];
  if (!declaration) throw new Error("Missing generated paths interface");
  return declaration.members
    .map((member) => {
      expect(generatorTS.isPropertySignature(member)).toBe(true);
      expect(member.name && generatorTS.isStringLiteral(member.name)).toBe(
        true,
      );
      if (!member.name || !generatorTS.isStringLiteral(member.name))
        throw new Error("Unexpected generated API path shape");
      return member.name.text;
    })
    .sort();
}

describe("PC20 client contract foundation", () => {
  it("PC20-CLIENT-001 freezes the independent shape inventory", () => {
    expect(sha256(corpusBytes)).toBe(FROZEN_CORPUS_SHA256);
    expect(corpus.definitions).toEqual([...DEFINITIONS]);
    expect(shapeCases).toHaveLength(174);
    expect(shapeCases.filter((row) => row.accepted)).toHaveLength(29);
    expect(new Set(shapeCases.map((row) => row.id)).size).toBe(174);
    for (const name of DEFINITIONS) {
      expect(
        shapeCases.some((row) => row.definition === name && row.accepted),
      ).toBe(true);
      expect(
        shapeCases.some((row) => row.definition === name && !row.accepted),
      ).toBe(true);
    }
    expect(corpus.proof_boundary).toContain("Synthetic");
  });

  // Explicit complete titles avoid Vitest parameter-value truncation/collisions.
  for (const row of shapeCases) {
    it(`PC20-CLIENT-SHAPE ${row.id}`, async () => {
      // Resolve before the negative-case catcher: a missing module is never
      // accepted as proof that the validator rejected the supplied value.
      const validateCacheContract = await resolveValidator();
      const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(() => {
        throw new Error("Unexpected shape-validation network effect");
      });
      try {
        // A frozen input alone could turn coercion/removal into TypeError and
        // accidentally bless an invalid implementation. Exercise mutable inputs
        // independently, then frozen inputs, preserving both original records.
        for (const frozen of [false, true]) {
          const copy = structuredClone(row.value);
          const input = frozen ? deepFreeze(copy) : copy;
          const before = JSON.stringify(input);
          if (row.accepted) {
            const returned = validateCacheContract(row.definition, input);
            expectDetached(returned, input);
            expect(JSON.parse(JSON.stringify(returned))).toStrictEqual(
              row.value,
            );
            expectDetached(
              validateCacheContract(row.definition, input),
              returned as Json,
            );
          } else rejected(validateCacheContract, row.definition, input);
          expect(JSON.stringify(input)).toBe(before);
          expect(input).toStrictEqual(row.value);
          expect(fetch).not.toHaveBeenCalled();
        }
      } finally {
        fetch.mockRestore();
      }
    });
  }

  it("PC20-CLIENT-002 rejects unknown definition names with bounded static errors", async () => {
    const validateCacheContract = await resolveValidator();
    const marker = "must-not-echo-cache-input";
    const sentinel = marker.repeat(40);
    for (const name of [
      "",
      "SessionView",
      "PromptCacheoption",
      "__proto__",
      "constructor",
      sentinel,
      null,
      1,
      {},
    ]) {
      const input = positive("PromptCacheOption");
      const before = structuredClone(input);
      const failure = rejected(validateCacheContract, name, input);
      expect(failure.message).not.toContain(marker);
      expect(input).toStrictEqual(before);
    }
  });

  it("PC20-CLIENT-003 never inserts defaults, strips fields or echoes rejected input", async () => {
    const validateCacheContract = await resolveValidator();
    const marker = "synthetic-rejected-value";
    const sentinel = marker.repeat(20);
    const unknownField = "synthetic_rejected_field";
    const extra = {
      ...object(positive("PromptCacheOption")),
      [unknownField]: sentinel,
    };
    const before = structuredClone(extra);
    const failure = rejected(validateCacheContract, "PromptCacheOption", extra);
    expect(failure.message).not.toContain(marker);
    expect(failure.message).not.toContain(unknownField);
    expect(extra).toStrictEqual(before);
    const missing = object(positive("PromptCacheChoice"));
    delete missing.policy_digest;
    const missingBefore = structuredClone(missing);
    rejected(validateCacheContract, "PromptCacheChoice", missing);
    expect(missing).toStrictEqual(missingBefore);
    expect(Object.hasOwn(missing, "policy_digest")).toBe(false);
  });

  it("PC20-CLIENT-004 keeps shape-only semantic countercontrols accepted", async () => {
    const validateCacheContract = await resolveValidator();
    for (const id of [
      "shape.PromptCacheOption.tuple_shape_only",
      "shape.ModelUsage.accounting_semantic_only",
      "shape.ModelUsage.duplicate_write_class_shape_only",
      "shape.PromptCacheCapabilities.duplicate_option_shape_only",
    ]) {
      const row = shapeCases.find((entry) => entry.id === id);
      expect(row?.accepted).toBe(true);
      if (!row)
        throw new Error("Missing independent semantic-boundary control");
      const input = deepFreeze(structuredClone(row.value));
      expectDetached(validateCacheContract(row.definition, input), input);
    }
  });

  it("PC20-CLIENT-005 exposes all ten exact generated return types from unknown input", async () => {
    const validateCacheContract = await resolveValidator();
    expectTypeOf<
      Parameters<typeof validateCacheContract>[0]
    >().toEqualTypeOf<CacheName>();
    expectTypeOf<
      Parameters<typeof validateCacheContract>[1]
    >().toEqualTypeOf<unknown>();
    const input = (name: CacheName): unknown => positive(name);
    expectTypeOf(
      validateCacheContract("CacheWriteUsage", input("CacheWriteUsage")),
    ).toEqualTypeOf<CacheTypes["CacheWriteUsage"]>();
    expectTypeOf(
      validateCacheContract("ModelUsage", input("ModelUsage")),
    ).toEqualTypeOf<CacheTypes["ModelUsage"]>();
    expectTypeOf(
      validateCacheContract(
        "PromptCacheCapabilities",
        input("PromptCacheCapabilities"),
      ),
    ).toEqualTypeOf<CacheTypes["PromptCacheCapabilities"]>();
    expectTypeOf(
      validateCacheContract("PromptCacheChoice", input("PromptCacheChoice")),
    ).toEqualTypeOf<CacheTypes["PromptCacheChoice"]>();
    expectTypeOf(
      validateCacheContract("PromptCacheOption", input("PromptCacheOption")),
    ).toEqualTypeOf<CacheTypes["PromptCacheOption"]>();
    expectTypeOf(
      validateCacheContract(
        "PromptCacheOptionsView",
        input("PromptCacheOptionsView"),
      ),
    ).toEqualTypeOf<CacheTypes["PromptCacheOptionsView"]>();
    expectTypeOf(
      validateCacheContract("PromptCachePolicy", input("PromptCachePolicy")),
    ).toEqualTypeOf<CacheTypes["PromptCachePolicy"]>();
    expectTypeOf(
      validateCacheContract(
        "ResolvedPromptCache",
        input("ResolvedPromptCache"),
      ),
    ).toEqualTypeOf<CacheTypes["ResolvedPromptCache"]>();
    expectTypeOf(
      validateCacheContract(
        "ServiceModelBinding",
        input("ServiceModelBinding"),
      ),
    ).toEqualTypeOf<CacheTypes["ServiceModelBinding"]>();
    expectTypeOf(
      validateCacheContract(
        "ServiceModelCacheAdmission",
        input("ServiceModelCacheAdmission"),
      ),
    ).toEqualTypeOf<CacheTypes["ServiceModelCacheAdmission"]>();
  });

  it("PC20-CLIENT-006 preserves required nullable fields, literal enums and nested generated records", () => {
    expectTypeOf<OptionalCacheFields>().toEqualTypeOf<never>();
    expectTypeOf<CacheTypes["PromptCacheOption"]["mode"]>().toEqualTypeOf<
      "automatic" | "disabled"
    >();
    expectTypeOf<CacheTypes["PromptCacheOption"]["ttl"]>().toEqualTypeOf<
      "provider_managed" | "30m" | "12h" | "5m" | "1h" | "none"
    >();
    expectTypeOf<
      CacheTypes["PromptCacheCapabilities"]["options"]
    >().toEqualTypeOf<CacheTypes["PromptCacheOption"][]>();
    expectTypeOf<
      CacheTypes["PromptCacheChoice"]["policy_digest"]
    >().toEqualTypeOf<string>();
    expectTypeOf<
      CacheTypes["PromptCachePolicy"]["max_retention_seconds"]
    >().toEqualTypeOf<number | null>();
    expectTypeOf<
      CacheTypes["PromptCacheOptionsView"]["default_option_id"]
    >().toEqualTypeOf<string | null>();
    expectTypeOf<CacheTypes["ResolvedPromptCache"]["option"]>().toEqualTypeOf<
      CacheTypes["PromptCacheOption"]
    >();
    expectTypeOf<
      CacheTypes["CacheWriteUsage"]["tokens"]
    >().toEqualTypeOf<number>();
    expectTypeOf<
      CacheTypes["ModelUsage"]["cache_write_breakdown"]
    >().toEqualTypeOf<CacheTypes["CacheWriteUsage"][]>();
    expectTypeOf<
      CacheTypes["ModelUsage"]["billed_cost_microunits"]
    >().toEqualTypeOf<number | null>();
    expectTypeOf<
      CacheTypes["ServiceModelBinding"]["owner"]["kind"]
    >().toEqualTypeOf<"case" | "job" | "run">();
    expectTypeOf<
      CacheTypes["ServiceModelCacheAdmission"]["binding"]
    >().toEqualTypeOf<CacheTypes["ServiceModelBinding"]>();
    expectTypeOf<
      CacheTypes["ServiceModelCacheAdmission"]["caching"]
    >().toEqualTypeOf<CacheTypes["ResolvedPromptCache"] | null>();
    expectTypeOf<
      components["schemas"]["ModelReceipt"]["usage"]
    >().toEqualTypeOf<CacheTypes["ModelUsage"]>();
    expectTypeOf<
      Extract<keyof components["schemas"]["ModelReceipt"], "usage_tokens">
    >().toEqualTypeOf<never>();
  });
});

describe("PC20 deterministic client generation", () => {
  it("PC20-CLIENT-GEN-001 preserves canonical source identities and pinned generator versions", () => {
    const openapi = readFileSync(join(PROJECT, "docs/contracts/openapi.json"));
    const domain = readFileSync(
      join(PROJECT, "docs/contracts/schemas/domain.schema.json"),
    );
    const packageJson = object(
      readJson(join(FRONTEND, "tools/openapi/package.json")),
    );
    const dependencies = object(packageJson.dependencies);
    expect(sha256(openapi)).toBe(FROZEN_OPENAPI_SHA256);
    expect(sha256(domain)).toBe(FROZEN_DOMAIN_SHA256);
    expect(identity).toStrictEqual({
      openapi_sha256: sha256(openapi),
      domain_schema_sha256: sha256(domain),
      generator: `openapi-typescript@${String(dependencies["openapi-typescript"])}`,
      generator_typescript: dependencies.typescript,
    });
    expect(dependencies["openapi-typescript"]).toBe("7.13.0");
    expect(dependencies.typescript).toBe("5.9.3");
    expect(generatorTS.version).toBe("5.9.3");
  });

  it("PC20-CLIENT-GEN-002 emits exactly the cache, foundation and accepted specialist closure", () => {
    const canonical = object(
      readJson(join(PROJECT, "docs/contracts/schemas/domain.schema.json")),
    );
    const definitions = object(canonical.$defs);
    expect(referenceClosure(definitions, DEFINITIONS)).toEqual([
      ...DEFINITIONS,
    ]);
    // Expected roots come from the independently frozen S21 corpus, never
    // from the generator or its output. Canonical definitions own the closure.
    const specialistBytes = readFileSync(
      join(PROJECT, "tests/slice021/corpus.json"),
    );
    expect(sha256(specialistBytes)).toBe(
      "44d26badca0bc48ac72de496c1385e0b6a76419eba942b76c843e7346b0dd2e0",
    );
    const roots = object(JSON.parse(specialistBytes.toString("utf8"))).roots;
    if (!Array.isArray(roots) || roots.length !== 27)
      throw new Error("Missing accepted specialist roots");
    const specialistRoots = roots.map((name: unknown) => {
      if (typeof name !== "string")
        throw new Error("Invalid accepted specialist root");
      return name;
    });
    const preserved = referenceClosure(definitions, [
      ...FOUNDATION_ROOTS,
      ...DEFINITIONS,
      ...specialistRoots,
    ]);
    // The accepted repository contract extends RunCreate independently of
    // the generator's explicit repository roots below.
    const inheritedRepository = referenceClosure(definitions, [
      "RunRepositorySelection",
    ]);
    expect(inheritedRepository).toEqual([
      "RepositorySourceRef",
      "RepositoryTargetRef",
      "RunRepositorySelection",
    ]);
    expect(
      referenceClosure(definitions, ["RunCreate"]).filter((name) =>
        inheritedRepository.includes(name),
      ),
    ).toEqual(inheritedRepository);
    const modelDraftRoots = [
      "ModelConnectionPage",
      "ModelConnectionCreate",
      "ModelConnectionRevision",
    ];
    const modelClosure = referenceClosure(definitions, [
      ...preserved,
      ...modelDraftRoots,
    ]);
    expect(modelClosure.filter((name) => !preserved.includes(name))).toEqual(
      [...modelDraftRoots].sort(),
    );
    // Existing public federation DTOs are explicitly admitted independently
    // of generator code; preserve the original cache/specialist/model proof.
    const federationRoots = [
      "FederationConnection",
      "FederationConnectionPage",
      "FederationDraftCommand",
      "FederationCredentialSubmission",
      "FederationCredentialMetadata",
      "AccessRevisionCommand",
    ];
    const federationClosure = referenceClosure(definitions, [
      ...modelClosure,
      ...federationRoots,
    ]);
    const workspaceRoots = [
      "CloudWorkspace",
      "CloudWorkspaceCreate",
      "CloudWorkspacePage",
    ];
    const workspaceClosure = referenceClosure(definitions, [
      ...federationClosure,
      ...workspaceRoots,
    ]);
    expect(
      workspaceClosure.filter((name) => !federationClosure.includes(name)),
    ).toEqual([...workspaceRoots, "SpecificationHeadReference"].sort());
    const authoringClosure = referenceClosure(definitions, [
      ...workspaceClosure,
      "AgentAuthoringOptions",
    ]);
    expect(
      authoringClosure.filter((name) => !workspaceClosure.includes(name)),
    ).toEqual([
      "AgentAuthoringOptions",
      "AgentBudgetProfile",
      "AgentResourceOption",
      "ResourceQuantities",
    ]);
    const configurationRoots = [
      "ProjectModelConfiguration",
      "ProjectModelConfigurationCommand",
      "ProjectModelOperation",
      "ProjectModelConfigurationPage",
      "ProjectModelConfigurationCreate",
      "ProjectModelConfigurationRevision",
    ];
    const configurationClosure = referenceClosure(definitions, [
      ...authoringClosure,
      ...configurationRoots,
    ]);
    expect(
      configurationClosure.filter((name) => !authoringClosure.includes(name)),
    ).toEqual(
      [
        ...configurationRoots,
        "ProjectModelSettings",
        "SupportedModelSettings",
      ].sort(),
    );
    const fileAndCredentialRoots = [
      "ExtensionUploadReceipt",
      "UploadAdmissionCreate",
      "UploadAdmission",
      "UploadComplete",
      "WorkspaceRevisionCreate",
      "WorkspaceRevision",
      "WorkspaceFilePage",
      "ModelConnectionOperation",
      "ModelConnectionCommand",
      "ProjectModelCredentialSubmission",
      "ProjectModelCatalogCheck",
    ];
    const filesClosure = referenceClosure(definitions, [
      ...configurationClosure,
      ...fileAndCredentialRoots,
    ]);
    expect(
      filesClosure.filter((name) => !configurationClosure.includes(name)),
    ).toEqual(
      [
        "UploadAdmissionCreate",
        "ExtensionUploadReceipt",
        "UploadAdmission",
        "UploadComplete",
        "WorkspaceRevisionCreate",
        "WorkspaceRevision",
        "WorkspaceFilePage",
        "ModelConnectionOperation",
        "ModelConnectionCommand",
        "ProjectModelCredentialSubmission",
        "ProjectModelCatalogCheck",
        "ModelCatalogObservation",
        "WorkspaceFile",
        "WorkspaceManifest",
        "WorkspaceManifestEntry",
      ].sort(),
    );
    const accessRoots = [
      "AccessGroup",
      "AccessGroupCreate",
      "AccessGroupUpdate",
      "AccessGroupPage",
      "AccessRole",
      "AccessRolePage",
      "AccessRoleCreate",
      "AccessRoleUpdate",
      "AccessRoleAssignment",
      "AccessRoleAssignmentCreate",
      "AccessRoleAssignmentPage",
      "AccessMutationReceipt",
    ];
    const accessClosure = referenceClosure(definitions, [
      ...filesClosure,
      ...accessRoots,
    ]);
    expect(
      accessClosure.filter((name) => !filesClosure.includes(name)),
    ).toEqual([...accessRoots, "AccessScope"].sort());
    const memberRoots = [
      "AccessMembershipPage",
      "AccessMembershipCommand",
      "ProjectMemberCandidatePage",
    ];
    const memberClosure = referenceClosure(definitions, [
      ...accessClosure,
      ...memberRoots,
    ]);
    expect(
      memberClosure.filter((name) => !accessClosure.includes(name)),
    ).toEqual(
      [...memberRoots, "AccessMembership", "ProjectMemberCandidate"].sort(),
    );
    const specificationRoots = [
      "SpecificationRevisionCreate",
      "SpecificationRevision",
      "SpecificationRevisionPage",
    ];
    const specificationClosure = referenceClosure(definitions, [
      ...memberClosure,
      ...specificationRoots,
    ]);
    expect(
      specificationClosure.filter((name) => !memberClosure.includes(name)),
    ).toEqual([...specificationRoots].sort());
    const federationTestClosure = referenceClosure(definitions, [
      ...specificationClosure,
      "FederationTestStart",
    ]);
    expect(
      federationTestClosure.filter(
        (name) => !specificationClosure.includes(name),
      ),
    ).toEqual(["FederationTestStart"]);
    expect(federationTestClosure).toHaveLength(142);
    const readinessRoots = [
      "SpecificationReadinessPreview",
      "SpecificationReadinessAssessmentCreate",
      "SpecificationReadinessAssessment",
      "SpecificationAccept",
    ];
    const readinessClosure = referenceClosure(definitions, [
      ...federationTestClosure,
      ...readinessRoots,
    ]);
    expect(
      readinessClosure.filter((name) => !federationTestClosure.includes(name)),
    ).toEqual([...readinessRoots].sort());
    expect(readinessClosure).toHaveLength(146);
    const activationClosure = referenceClosure(definitions, [
      ...readinessClosure,
      "FederationActivate",
    ]);
    expect(
      activationClosure.filter((name) => !readinessClosure.includes(name)),
    ).toEqual(["FederationActivate"]);
    expect(activationClosure).toHaveLength(147);
    const nativeProfileRoots = [
      "NativeIntegrationProfile",
      "NativeIntegrationProfileCreate",
      "NativeIntegrationProfileRevision",
      "NativeIntegrationProfilePage",
      "NativeResourceCommand",
      "AdminOperation",
    ];
    const nativeClosure = referenceClosure(definitions, [
      ...activationClosure,
      ...nativeProfileRoots,
    ]);
    expect(
      nativeClosure.filter((name) => !activationClosure.includes(name)),
    ).toEqual(
      [
        ...nativeProfileRoots,
        "NativeEndpointPolicy",
        "ServiceTarget",
        "SmtpConnectionTestReceipt",
      ].sort(),
    );
    expect(nativeClosure).toHaveLength(156);
    const expected = referenceClosure(definitions, [
      ...nativeClosure,
      "CaseCreate",
      "Case",
      "CommandReceipt",
    ]);
    expect(expected.filter((name) => !nativeClosure.includes(name))).toEqual(
      [
        "CaseCreate",
        "Case",
        "CommandReceipt",
        "EventCursor",
        "WorkAuthorizationState",
        "WorkSteeringState",
      ].sort(),
    );
    expect(expected).toHaveLength(162);
    const connectionRoots = [
      "IntegrationIdentityRequest",
      "IntegrationIdentity",
      "IntegrationIdentityPage",
      "ConnectionCreate",
      "ConnectionCommand",
      "CredentialConnection",
      "CredentialConnectionPage",
    ];
    const current = referenceClosure(definitions, [
      ...expected,
      ...connectionRoots,
    ]);
    expect(current.filter((name) => !expected.includes(name))).toEqual(
      [
        ...connectionRoots,
        "SecretRef",
        "SmtpAuthentication",
        "SmtpSubmissionProfile",
      ].sort(),
    );
    expect(current).toHaveLength(172);
    const workspaceAccessRoots = [
      "WorkspaceMembership",
      "WorkspaceCapabilitySelection",
    ];
    const workspaceAccessClosure = referenceClosure(definitions, [
      ...current,
      ...workspaceAccessRoots,
    ]);
    expect(
      workspaceAccessClosure.filter((name) => !current.includes(name)),
    ).toEqual([...workspaceAccessRoots].sort());
    expect(workspaceAccessClosure).toHaveLength(174);
    expect(referenceClosure(definitions, ["CaseMessage"])).toEqual([
      "CaseMessage",
    ]);
    const messageClosure = referenceClosure(definitions, [
      ...workspaceAccessClosure,
      "CaseMessage",
    ]);
    expect(
      messageClosure.filter((name) => !workspaceAccessClosure.includes(name)),
    ).toEqual(["CaseMessage"]);
    expect(messageClosure).toHaveLength(175);
    const platformActivationClosure = referenceClosure(definitions, [
      ...messageClosure,
      "PlatformFederationActivate",
    ]);
    expect(
      platformActivationClosure.filter(
        (name) => !messageClosure.includes(name),
      ),
    ).toEqual(["PlatformFederationActivate"]);
    expect(platformActivationClosure).toHaveLength(176);
    const repositoryRoots = [
      "RepositoryResolveRequest",
      "RepositoryResolveResponse",
      "RunRepositorySelection",
      "RepositoryManifest",
      "RepositoryCheckout",
      "TaskAssignment",
      "RepositoryTaskResult",
      "RepositoryIntegration",
    ];
    const repositoryClosure = referenceClosure(definitions, [
      ...platformActivationClosure,
      ...repositoryRoots,
    ]);
    expect(
      repositoryClosure.filter(
        (name) => !platformActivationClosure.includes(name),
      ),
    ).toEqual([
      "RepositoryCheckout",
      "RepositoryIntegration",
      "RepositoryManifest",
      "RepositoryManifestEntry",
      "RepositoryResolveRequest",
      "RepositoryResolveResponse",
      "TaskAssignment",
    ]);
    expect(repositoryClosure).toHaveLength(183);
    const lifecycleClosure = referenceClosure(definitions, [
      ...repositoryClosure,
      "AccessProjectLifecycleCommand",
    ]);
    expect(
      lifecycleClosure.filter((name) => !repositoryClosure.includes(name)),
    ).toEqual(["AccessProjectLifecycleCommand"]);
    expect(lifecycleClosure).toHaveLength(184);
    const workspaceLifecycleClosure = referenceClosure(definitions, [
      ...lifecycleClosure,
      "WorkspaceLifecycleCommand",
      "WorkOperation",
    ]);
    expect(
      workspaceLifecycleClosure.filter(
        (name) => !lifecycleClosure.includes(name),
      ),
    ).toEqual(["WorkOperation", "WorkspaceLifecycleCommand"]);
    expect(workspaceLifecycleClosure).toHaveLength(186);
    const cancellationClosure = referenceClosure(definitions, [
      ...workspaceLifecycleClosure,
      "CaseControl",
      "CancellationReceipt",
    ]);
    expect(
      cancellationClosure.filter(
        (name) => !workspaceLifecycleClosure.includes(name),
      ),
    ).toEqual(["CancellationReceipt", "CaseControl"]);
    expect(cancellationClosure).toHaveLength(188);
    const toolSetupClosure = referenceClosure(definitions, [
      ...cancellationClosure,
      "AgentToolSetupWrite",
      "AgentToolSetupRecord",
    ]);
    expect(
      toolSetupClosure.filter((name) => !cancellationClosure.includes(name)),
    ).toEqual([
      "AgentToolInstallationReference",
      "AgentToolSetupContext",
      "AgentToolSetupRecord",
      "AgentToolSetupWrite",
    ]);
    expect(toolSetupClosure).toHaveLength(192);
    const extensionClosure = referenceClosure(definitions, [
      ...toolSetupClosure,
      "ExtensionPackage",
      "ExtensionInstallRequest",
      "ExtensionInstallation",
      "ExtensionInstallationPage",
      "ExtensionScopeView",
      "ExtensionLifecycleCommand",
      "ExtensionQualificationEvidence",
      "ExtensionRevisionCommand",
    ]);
    expect(
      extensionClosure.filter((name) => !toolSetupClosure.includes(name)),
    ).toEqual([
      "CapabilityMetadata",
      "ExtensionAccess",
      "ExtensionInstallRequest",
      "ExtensionInstallation",
      "ExtensionInstallationPage",
      "ExtensionLifecycleCommand",
      "ExtensionPackage",
      "ExtensionQualificationEvidence",
      "ExtensionRevisionCommand",
      "ExtensionScopeView",
      "ExtensionSource",
      "HookManifest",
      "MCPServerDefinition",
      "SkillDefinition",
      "SkillFile",
    ]);
    expect(extensionClosure).toHaveLength(207);
    const foundationExtensionClosure = referenceClosure(definitions, [
      ...extensionClosure,
      "FoundationInstallRequest",
    ]);
    expect(
      foundationExtensionClosure.filter(
        (name) => !extensionClosure.includes(name),
      ),
    ).toEqual(["FoundationInstallRequest"]);
    expect(foundationExtensionClosure).toHaveLength(208);
    // Accepted control/configuration contracts extend the retained foundation
    // closure. Their canonical references, not generated output, define it.
    const controlBrowserClosure = referenceClosure(definitions, [
      ...foundationExtensionClosure,
      "AgentInvocationReceipt",
      "AgentInvocationPublicHead",
      "AgentInvocationView",
      "CaseJiraQualification",
      "CaseJiraQualificationHead",
      "CaseJiraAuthoritySnapshot",
      "CaseJiraPayload",
      "CaseJiraOperationBinding",
      "CaseJiraCandidate",
      "CaseJiraOperation",
      "MandatoryDutyPolicyDefinition",
      "MandatoryDutyPolicyCommand",
      "PolicyPublicationReceipt",
      "MandatoryDutyPolicyView",
      "MandatoryDutyAgentReference",
      "MandatoryDutyAuthoredReference",
      "MandatoryDutyAssignmentCommand",
      "MandatoryDutyAssignmentReceipt",
      "ActionTemplate",
    ]);
    expect(controlBrowserClosure).toHaveLength(237);
    const browserClosure = referenceClosure(definitions, [
      ...controlBrowserClosure,
      "RunPage",
      "TaskGroupPage",
      "TaskViewPage",
    ]);
    expect(
      browserClosure.filter((name) => !controlBrowserClosure.includes(name)),
    ).toEqual([
      "Run",
      "RunPage",
      "TaskGroup",
      "TaskGroupPage",
      "TaskView",
      "TaskViewPage",
    ]);
    expect(browserClosure).toHaveLength(243);
    const currentControlClosure = referenceClosure(definitions, [
      ...controlBrowserClosure,
      "ApplicationServiceDatabaseBinding",
      "DeploymentProfile",
    ]);
    expect(currentControlClosure).toHaveLength(297);
    expect(new Set([...currentControlClosure, ...browserClosure]).size).toBe(
      303,
    );
    expect(currentControlClosure).toContain("AsaExecutionSelection");
    expect(
      currentControlClosure.filter(
        (name) => !foundationExtensionClosure.includes(name),
      ),
    ).toHaveLength(89);
    const generated = object(runtimeSchema.$defs);
    const serverOnly = currentControlClosure.filter(
      (name) => !browserClosure.includes(name),
    );
    expect(serverOnly).toHaveLength(60);
    expect(serverOnly).toContain("ProjectModelDraftSourcePins");
    const packaged = object(
      object(
        readJson(
          join(PROJECT, "src/ai_support/data/schemas/domain.schema.json"),
        ),
      ).$defs,
    );
    for (const name of serverOnly) {
      expect(packaged[name]).toStrictEqual(definitions[name]);
      expect(Object.hasOwn(generated, name)).toBe(false);
    }
    expect(Object.keys(generated).sort()).toEqual(browserClosure);
    expect(runtimeSchema.$schema).toBe(canonical.$schema);
    for (const name of browserClosure)
      expect(generated[name]).toStrictEqual(definitions[name]);
  });

  it("PC20-CLIENT-GEN-003 adds internal component types without inventing OpenAPI routes", () => {
    const canonical = object(
      readJson(join(PROJECT, "docs/contracts/openapi.json")),
    );
    const generated = readFileSync(join(PROJECT, GENERATED[0]), "utf8");
    expect(declaredPaths(generated)).toEqual(
      Object.keys(object(canonical.paths)).sort(),
    );
    // ServiceModelCacheAdmission is an internal record and must not need a
    // route added to canonical OpenAPI just to make its generated type exist.
    expect(Object.hasOwn(object(canonical.components), "schemas")).toBe(false);
    expect(JSON.stringify(canonical)).not.toContain(
      "#/$defs/ServiceModelCacheAdmission",
    );
  });

  it(
    "PC20-CLIENT-GEN-004 checks clean output twice without changing bytes or metadata",
    { timeout: 15_000 },
    () => {
      withGeneratorFixture((root) => {
        const before = fixtureSnapshot(root);
        generatorCheck(root);
        expect(fixtureSnapshot(root)).toStrictEqual(before);
        generatorCheck(root);
        expect(fixtureSnapshot(root)).toStrictEqual(before);
      });
    },
  );

  for (const file of GENERATED) {
    it(`PC20-CLIENT-GEN-STALE ${file}`, { timeout: 15_000 }, () => {
      withGeneratorFixture((root) => {
        const target = join(root, file);
        writeFileSync(target, readFileSync(target, "utf8") + "\n");
        const before = fixtureSnapshot(root);
        generatorCheck(root, [basename(file)]);
        expect(fixtureSnapshot(root)).toStrictEqual(before);
      });
    });
  }

  for (const file of GENERATED) {
    it(`PC20-CLIENT-GEN-MISSING ${file}`, { timeout: 15_000 }, () => {
      withGeneratorFixture((root) => {
        unlinkSync(join(root, file));
        const before = fixtureSnapshot(root);
        generatorCheck(root, [basename(file)]);
        expect(fixtureSnapshot(root)).toStrictEqual(before);
        expect(existsSync(join(root, file))).toBe(false);
      });
    });
  }

  for (const file of [
    "docs/contracts/openapi.json",
    "docs/contracts/schemas/domain.schema.json",
    "docs/contracts/human-access.json",
  ]) {
    it(`PC20-CLIENT-GEN-SOURCE ${file}`, { timeout: 15_000 }, () => {
      withGeneratorFixture((root) => {
        // Whitespace preserves schema semantics but changes its exact source
        // identity. --check must detect it without rewriting any artifact.
        const target = join(root, file);
        writeFileSync(target, readFileSync(target, "utf8") + "\n");
        const before = fixtureSnapshot(root);
        generatorCheck(root, [
          file.endsWith("human-access.json")
            ? "custom-role-permissions.json"
            : "identity.json",
        ]);
        expect(fixtureSnapshot(root)).toStrictEqual(before);
      });
    });
  }
});
