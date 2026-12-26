/** 100 % in basis points, like in the API */
export const FULL = 10_000;

/** Users type percent, with up to two decimals. */
export function toBps(percent: string): number {
  return Math.round(Number(percent) * 100);
}

export function sumBps(percents: string[]): number {
  return percents.reduce((sum, percent) => sum + toBps(percent), 0);
}

/** Weights that are exactly 100 % together: the first ones get what is left after the division. */
export function splitEvenly(count: number): string[] {
  const share = Math.floor(FULL / count);
  const rest = FULL - share * count;
  return Array.from({ length: count }, (_, index) =>
    String((share + (index < rest ? 1 : 0)) / 100),
  );
}
