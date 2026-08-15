"use client";

import type { ReactNode } from "react";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";

/**
 * A button whose action is asked about first.
 *
 * Written once and used by every screen with something irreversible on it, which was eight
 * calls to `window.confirm` across five files before this. The native dialog cost nothing to
 * write and was wrong in
 * three ways that matter here: it blocks the whole browser tab while it is open, it renders in
 * the operating system's language rather than the one the operator chose in this app's own
 * header, and it cannot be styled — so the one moment the interface most needs to look
 * deliberate was the one moment it looked like a script from 2003.
 *
 * **The question is the title.** The confirmations this app already had are full sentences
 * naming the thing — "delete the tool get_order?" — so a separate title above one would be a
 * heading invented to sit over a sentence that already says everything.
 */
export function ConfirmButton({
  question,
  confirmLabel,
  onConfirm,
  children,
  disabled = false,
  variant = "destructive",
}: {
  /** The whole question, already translated and already naming what it is about. */
  question: string;
  /** What the confirming button says. Repeats the verb of the trigger, never "OK". */
  confirmLabel: string;
  onConfirm: () => void | Promise<void>;
  children: ReactNode;
  disabled?: boolean;
  variant?: "destructive" | "outline";
}) {
  const { t } = useI18n();

  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button type="button" size="sm" variant={variant} disabled={disabled}>
          {children}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{question}</AlertDialogTitle>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
          {/* The confirming button carries the destructive colour, not the trigger's variant:
              a cancel and a confirm that look alike is how somebody confirms by aim. */}
          <AlertDialogAction
            onClick={() => void onConfirm()}
            className="bg-destructive text-white hover:bg-destructive/90"
          >
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
