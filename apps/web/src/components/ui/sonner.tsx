"use client"

/**
 * Modified from the shadcn registry: the generated version reads the palette from
 * `next-themes`, which this project deliberately does not use — the theme is a cookie the
 * server resolves and a class it stamps on `<html>` (see `src/theme/theme.ts`), and adding a
 * client-side theme store to colour a toast would be a second source of truth for the one
 * fact the whole mechanism rests on.
 *
 * So the palette arrives as a prop from the layout, which already knows it. Re-running
 * `shadcn add sonner` overwrites this file and brings `next-themes` back with it.
 */

import { Toaster as Sonner, type ToasterProps } from "sonner"
import { CircleCheckIcon, InfoIcon, TriangleAlertIcon, OctagonXIcon, Loader2Icon } from "lucide-react"

const Toaster = ({ theme = "system", ...props }: ToasterProps) => {
  return (
    <Sonner
      theme={theme}
      className="toaster group"
      icons={{
        success: (
          <CircleCheckIcon className="size-4" />
        ),
        info: (
          <InfoIcon className="size-4" />
        ),
        warning: (
          <TriangleAlertIcon className="size-4" />
        ),
        error: (
          <OctagonXIcon className="size-4" />
        ),
        loading: (
          <Loader2Icon className="size-4 animate-spin" />
        ),
      }}
      style={
        {
          "--normal-bg": "var(--popover)",
          "--normal-text": "var(--popover-foreground)",
          "--normal-border": "var(--border)",
          "--border-radius": "var(--radius)",
        } as React.CSSProperties
      }
      toastOptions={{
        classNames: {
          toast: "cn-toast",
        },
      }}
      {...props}
    />
  )
}

export { Toaster }
