import { describe, expect, test } from "vitest";
import { MUTED_KEY, readMuted, writeMuted } from "./mutes";

const memory = (initial: Record<string, string> = {}) => {
  const data: Record<string, string> = { ...initial };
  return {
    getItem: (k: string) => (k in data ? data[k] : null),
    setItem: (k: string, v: string) => {
      data[k] = v;
    },
  };
};

describe("mutes storage", () => {
  test.each([
    ["null", {}],
    ["invalid JSON", { [MUTED_KEY]: "{" }],
    ["a non-array", { [MUTED_KEY]: '{"a":1}' }],
    ["a non-number item", { [MUTED_KEY]: '["x"]' }],
  ])("readMuted returns an empty set for %s", (_name, initial) => {
    expect(readMuted(memory(initial))).toEqual(new Set());
  });

  test("readMuted ignores non-integers", () => {
    expect(readMuted(memory({ [MUTED_KEY]: '[1,"x",2.5,null,3]' }))).toEqual(new Set([1, 3]));
  });

  test("a storage that throws gives an empty set", () => {
    const broken = { getItem: () => { throw new Error("denied"); } };
    expect(readMuted(broken)).toEqual(new Set());
  });

  test("round-trips ids", () => {
    const s = memory();
    writeMuted([3, 7], s);
    expect(readMuted(s)).toEqual(new Set([3, 7]));
  });
});
