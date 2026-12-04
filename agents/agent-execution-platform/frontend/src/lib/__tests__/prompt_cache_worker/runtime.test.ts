import { describe, expect, it } from "vitest";
import { validateCacheContract } from "../../prompt-cache-contracts";

describe("cache contract JavaScript boundary", () => {
  it.each([NaN, Infinity, -Infinity])(
    "rejects non-JSON token count %s",
    (tokens) => {
      expect(() =>
        validateCacheContract("CacheWriteUsage", {
          billing_class: "5m",
          tokens,
        }),
      ).toThrow("Invalid cache contract");
    },
  );

  it("does not accept inherited required fields", () => {
    const input: unknown = Object.create({ billing_class: "5m", tokens: 1 });
    expect(() => validateCacheContract("CacheWriteUsage", input)).toThrow(
      "Invalid cache contract",
    );
  });

  it("returns independent mutable records from a frozen input", () => {
    const input = Object.freeze({ billing_class: "5m", tokens: 1 });
    const first = validateCacheContract("CacheWriteUsage", input);
    const second = validateCacheContract("CacheWriteUsage", input);
    first.tokens = 2;
    expect(input.tokens).toBe(1);
    expect(second.tokens).toBe(1);
  });
});
