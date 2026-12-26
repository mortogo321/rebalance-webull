import Link from "next/link";
import { type ComponentProps, type ReactNode, useId } from "react";

const BUTTON =
  "inline-flex h-9 cursor-pointer items-center justify-center rounded-lg px-4 text-sm font-medium hover:opacity-85 disabled:pointer-events-none disabled:opacity-50 group-aria-busy:pointer-events-none group-aria-busy:opacity-50";
const VARIANTS = {
  primary: "bg-accent text-accent-ink",
  secondary: "border border-border bg-surface",
  danger: "border border-border bg-surface text-negative",
};
type Variant = keyof typeof VARIANTS;

export function Button({
  variant = "primary",
  ...props
}: ComponentProps<"button"> & { variant?: Variant }) {
  return <button type="submit" className={`${BUTTON} ${VARIANTS[variant]}`} {...props} />;
}

/** A link that looks like a button */
export function ButtonLink({
  variant = "primary",
  ...props
}: ComponentProps<typeof Link> & { variant?: Variant }) {
  return <Link prefetch={false} className={`${BUTTON} ${VARIANTS[variant]}`} {...props} />;
}

export function Card({
  title,
  extra,
  children,
}: {
  title: string;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-border bg-surface">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-4">
        <h2 className="text-sm font-semibold">{title}</h2>
        {extra}
      </header>
      <div className="space-y-4 px-5 py-4 text-sm">{children}</div>
    </section>
  );
}

const GOOD = "border-positive/25 bg-positive/12 text-positive";
const ACTIVE = "border-accent/25 bg-accent/12 text-accent";
const TONES = {
  paused: "border-border text-muted",
  running: ACTIVE,
  open: ACTIVE,
  succeeded: GOOD,
  filled: GOOD,
  failed: "border-negative/25 bg-negative/12 text-negative",
};

/** The status of a bot, a run or an order */
export function Badge({ status }: { status: keyof typeof TONES }) {
  return (
    <span
      className={`rounded-full border px-2 py-0.5 text-xs font-medium capitalize ${TONES[status]}`}
    >
      {status}
    </span>
  );
}

export const INPUT = "h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm";

export function Field({
  label,
  hint,
  ...props
}: ComponentProps<"input"> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-xs font-medium text-muted">
        {label}
      </label>
      <input id={id} aria-describedby={hint && `${id}-hint`} className={INPUT} {...props} />
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Wide tables scroll on their own, and not the whole page. */
export function Table({ children }: { children: ReactNode }) {
  return (
    // Without "relative", texts for screen readers would still make the page wider
    <div className="relative overflow-x-auto">
      <table className="w-full text-sm tabular-nums">{children}</table>
    </div>
  );
}
