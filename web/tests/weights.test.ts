import { expect, test } from "bun:test";
import { FULL, splitEvenly, sumBps, toBps } from "@/lib/weights";

test("percent become basis points without rounding errors", () => {
  // 1.15 * 100 is 114.99999999999999
  expect(toBps("1.15")).toBe(115);
  expect(toBps("33.33")).toBe(3333);
  expect(toBps("")).toBe(0);
});

test("weights that look like 100 % are exactly 100 %", () => {
  expect(sumBps(["33.33", "33.33", "33.34"])).toBe(FULL);
  expect(sumBps(["33.33", "33.33", "33.33"])).toBe(9_999);
});

test("an even split is always exactly 100 %", () => {
  expect(splitEvenly(3)).toEqual(["33.34", "33.33", "33.33"]);
  for (let count = 1; count <= 20; count++) {
    const weights = splitEvenly(count);
    expect(weights).toHaveLength(count);
    expect(sumBps(weights)).toBe(FULL);
  }
});
