/**
 * Turning a failure into the sentence an operator reads, in their language.
 *
 * Three sources of failure and three shapes of answer, and the interesting one is the middle:
 * a refusal from the API arrives as an English sentence *and* a code, and which of the two
 * reaches the screen is the whole design. The code when we have a translation for it; the
 * sentence when we do not — never a blank, and never the code itself, which would tell an
 * operator `tool_name_taken` and nothing else.
 */

import { describe, expect, test } from "vitest";

import enUS from "./en-US.json";
import ptBR from "./pt-BR.json";
import { type Dictionary, t } from "./dictionaries";
import { describeFailure } from "./errors";

/** `t` bound to one dictionary, which is what every caller of `describeFailure` passes. */
const using = (dictionary: Dictionary) => (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
  t(dictionary, key, values);

describe("a refusal from the API", () => {
  test("a code we know is answered in the operator's language", () => {
    const failure = {
      source: "server",
      status: 409,
      detail: "a tool with that name already exists",
      code: "tool_name_taken",
    } as const;

    expect(describeFailure(failure, using(ptBR))).toBe(
      "Recusado pelo servidor (HTTP 409): já existe uma ferramenta com esse nome",
    );
  });

  test("a code we do not know falls back to the API's own sentence", () => {
    // Not a bug and not a blank: a refusal nobody has translated yet still has to say what
    // happened, and English is what the API speaks.
    const failure = {
      source: "server",
      status: 500,
      detail: "something nobody named",
      code: "brand_new_condition",
    } as const;

    expect(describeFailure(failure, using(ptBR))).toBe(
      "Recusado pelo servidor (HTTP 500): something nobody named",
    );
  });

  test("a refusal with no code at all is the same fallback", () => {
    // FastAPI's own 404 for an unknown path, or a gateway's HTML page.
    expect(
      describeFailure({ source: "server", status: 404, detail: "Not Found" }, using(enUS)),
    ).toBe("Rejected by the server (HTTP 404): Not Found");
  });
});

describe("a field the operator has to fix", () => {
  test("the box is named in the operator's language, not by its API key", () => {
    // And the sentence is one key, not a label glued to a phrase: Portuguese agrees
    // adjectives with the noun, so "é obrigatória" or "é obrigatório" would depend on the
    // field — which is why the wording is neutral rather than parameterised by gender.
    expect(
      describeFailure(
        { source: "field", field: "cron_expression", problem: { reason: "requiredCron" } },
        using(ptBR),
      ),
    ).toBe("Expressão cron: campo obrigatório para um agendamento");
  });

  test("a field with no label of its own is named as it arrived", () => {
    // The fallback exists so a new field cannot render a blank where a name belongs.
    expect(
      describeFailure(
        { source: "field", field: "whatever", problem: { reason: "required" } },
        using(enUS),
      ),
    ).toBe("whatever is required");
  });

  test("the parser's own complaint is carried through untranslated", () => {
    // V8 wrote it and it carries the position, which is the useful half. A dictionary
    // cannot translate a message it has never seen.
    const sentence = describeFailure(
      {
        source: "field",
        field: "config",
        problem: { reason: "invalidJson", detail: "Unexpected end of JSON input" },
      },
      using(ptBR),
    );

    expect(sentence).toContain("Unexpected end of JSON input");
    expect(sentence).toContain("não é JSON válido");
  });

  test("the type that was found is a word, not a token", () => {
    expect(
      describeFailure(
        { source: "field", field: "config", problem: { reason: "notAnObject", found: "array" } },
        using(ptBR),
      ),
    ).toBe("Configuração precisa ser um objeto JSON, e não uma lista");
  });
});

describe("a request that never arrived", () => {
  test("it is not reported as the server refusing something", () => {
    // There is no status to show, and telling an operator the server rejected something it
    // never received sends them to edit a form that was fine.
    expect(describeFailure({ source: "transport", detail: "fetch failed" }, using(ptBR))).toBe(
      "A requisição não se completou: fetch failed",
    );
  });
});
