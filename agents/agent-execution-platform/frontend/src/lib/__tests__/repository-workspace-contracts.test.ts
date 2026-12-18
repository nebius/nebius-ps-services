import { describe, expect, it } from "vitest";
import examples from "../../../../tests/fixtures/repository_workspaces.json";
import { validateRunCreate } from "../repository-contracts";

describe("explicit Run repository input", () => {
  it.each(["refs/heads/a\u2028b", "refs/heads/a\u2029b"])(
    "accepts Git-valid Unicode ref %j consistently with Python",
    (base_ref) => {
      const value = {
        ...examples.run,
        repositories: [{ ...examples.selection, base_ref }],
      };
      expect(validateRunCreate(value)).toBe(value);
    },
  );
  it("preserves omitted repositories without defaults or mutation", () => {
    const value = structuredClone(examples.run);
    expect(validateRunCreate(value)).toBe(value);
    expect(value).toEqual(examples.run);
    expect(value).not.toHaveProperty("repositories");
  });

  it.each([1, 16])("accepts %i unique repository selections", (count) => {
    const value = {
      ...examples.run,
      repositories: Array.from({ length: count }, (_, index) => ({
        ...examples.selection,
        repository_id: `repo-${index}`,
      })),
    };
    expect(validateRunCreate(value)).toBe(value);
  });

  it.each([
    [],
    null,
    [examples.selection, examples.selection],
    [examples.selection, { ...examples.selection, base_ref: "refs/tags/v1" }],
    Array.from({ length: 17 }, (_, index) => ({
      ...examples.selection,
      repository_id: `repo-${index}`,
    })),
  ])("rejects an invalid selection collection %j", (repositories) => {
    expect(() =>
      validateRunCreate({ ...examples.run, repositories }),
    ).toThrow();
  });

  it.each([
    { base_ref: "HEAD" },
    { base_ref: "refs/heads/main~1" },
    { base_ref: "refs/heads/a.lock/b" },
    { base_ref: "refs/heads/a/.hidden" },
    { base_ref: "refs/heads/main\n" },
    { repository_revision: Number.MAX_SAFE_INTEGER + 1 },
    { repository_revision: "1" },
    { repository_revision: true },
    { mode: "propose_changes" },
    { target_ref: "refs/heads/main" },
    { expected_target_commit: "c".repeat(40) },
    { expected_base_commit: "abbreviated" },
    { credentials: "forged" },
  ])("rejects malformed or mode-incompatible input %j", (change) => {
    expect(() =>
      validateRunCreate({
        ...examples.run,
        repositories: [{ ...examples.selection, ...change }],
      }),
    ).toThrow();
  });

  it("accepts a proposal with both exact target expectations", () => {
    const value = {
      ...examples.run,
      repositories: [
        {
          ...examples.selection,
          mode: "propose_changes",
          target_ref: "refs/heads/main",
          expected_target_commit: "c".repeat(40),
        },
      ],
    };
    expect(validateRunCreate(value)).toBe(value);
  });
});
