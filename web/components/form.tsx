"use client";

import { type ReactNode, type SubmitEvent, startTransition, useActionState } from "react";

export interface FormState {
  error?: string;
}

export type FormAction = (state: FormState, form: FormData) => Promise<FormState>;

/** Sends its fields to a server action, and shows why it did not work. */
export function Form({
  action,
  question,
  className = "space-y-4",
  children,
}: {
  action: FormAction;
  /** The user has to confirm this first */
  question?: string;
  className?: string;
  children: ReactNode;
}) {
  const [state, submit, isPending] = useActionState(action, {});

  // `action` alone works too, also before this script is there. But then React empties the fields
  // each time, and users would have to type everything again after a mistake.
  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isPending || (question && !confirm(question))) {
      return;
    }
    const form = new FormData(event.currentTarget, event.nativeEvent.submitter);
    startTransition(() => submit(form));
  }

  return (
    <form
      action={submit}
      onSubmit={handleSubmit}
      aria-busy={isPending}
      className={`group ${className}`}
    >
      {children}
      {state.error && (
        <p role="alert" className="text-sm text-negative">
          {state.error}
        </p>
      )}
    </form>
  );
}
