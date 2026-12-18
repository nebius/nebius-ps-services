import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

// All object keys in these closed DTOs are ASCII. Strings remain unchanged.
export function authoringContent(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(
          Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
        )
      : item,
  );
}
export function authoringDigest(value: unknown): string {
  return bytesToHex(sha256(new TextEncoder().encode(authoringContent(value))));
}
