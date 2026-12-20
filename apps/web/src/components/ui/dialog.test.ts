import { describe, expect, it } from "vitest";

import { DIALOG_SIZE_CLASSES, dialogSizeClass, type DialogSize } from "./dialog";

describe("Dialog size variants", () => {
  it("defaults to sm size (sm:max-w-sm) when size is omitted", () => {
    expect(dialogSizeClass()).toBe("sm:max-w-sm");
  });

  it("maps each supported size to the expected responsive class", () => {
    const expected: Record<DialogSize, string> = {
      sm: "sm:max-w-sm",
      md: "sm:max-w-md",
      lg: "sm:max-w-lg",
      xl: "sm:max-w-2xl",
      "2xl": "sm:max-w-4xl",
      full: "sm:max-w-[calc(100vw-4rem)] max-h-[calc(100vh-4rem)]",
    };

    for (const [size, className] of Object.entries(expected)) {
      expect(dialogSizeClass(size as DialogSize)).toBe(className);
      expect(DIALOG_SIZE_CLASSES[size as DialogSize]).toBe(className);
    }
  });

  it("handles unknown or fallback size gracefully", () => {
    // @ts-expect-error test fallback for unexpected values
    expect(dialogSizeClass("unknown")).toBe("sm:max-w-sm");
  });
});
