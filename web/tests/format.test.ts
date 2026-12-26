import { expect, test } from "bun:test";
import { describeRule, filledShares, money, percent, shares } from "@/lib/format";

test("money has cents, also if it comes as a text", () => {
  expect(money(20_000)).toBe("$20,000.00");
  expect(money("1234.5000")).toBe("$1,234.50");
  expect(money(-5)).toBe("-$5.00");
});

test("shares only have the decimals that they need", () => {
  expect(shares("12.00000000")).toBe("12");
  expect(shares(0.00001)).toBe("0.00001");
  expect(shares("1234.5")).toBe("1,234.5");
});

test("an order that is not complete says how much of it is", () => {
  const order = { quantity: 1500, filled_quantity: 2.5 };
  expect(filledShares({ ...order, status: "failed" })).toBe("2.5 of 1,500");
  // The broker still works on this one
  expect(filledShares({ ...order, status: "open" })).toBe("1,500");
  expect(filledShares({ quantity: 3, filled_quantity: 3, status: "filled" })).toBe("3");
});

test("percent come from basis points", () => {
  expect(percent(10_000)).toBe("100.00 %");
  expect(percent(5)).toBe("0.05 %");
});

test("the rule names the interval, the drift limit, or both", () => {
  expect(describeRule({ interval_minutes: 60, drift_limit_bps: null })).toBe(
    "Trades every 60 minutes",
  );
  expect(describeRule({ interval_minutes: null, drift_limit_bps: 525 })).toBe(
    "Trades when a stock is 5.25 % away from its target",
  );
  expect(describeRule({ interval_minutes: 60, drift_limit_bps: 500 })).toBe(
    "Trades every 60 minutes, or when a stock is 5 % away from its target",
  );
});
