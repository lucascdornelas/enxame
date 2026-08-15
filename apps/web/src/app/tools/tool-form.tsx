"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Tool } from "@/lib/api";
import { draftFromTool, failureFrom, toolFromDraft, type ToolKind } from "@/lib/forms";

const EXAMPLE_SCHEMA = JSON.stringify(
  { type: "object", properties: { city: { type: "string" } }, required: ["city"] },
  null,
  2,
);

const EXAMPLE_CONFIG = JSON.stringify(
  { method: "GET", url_template: "https://api.example.com/weather/{city}" },
  null,
  2,
);

const EXAMPLE_EXPRESSION = "data[?status == 'late'] | {count: length(@), total: sum(@[].value)}";

/**
 * Register a tool.
 *
 * It calls `api.createTool` rather than `fetch("/api/tools")`: the client is what turns
 * `{"detail": ...}` into a sentence and keeps the status, and a hand-rolled `fetch` here
 * would put a raw JSON body in front of the operator — the exact defect the client was
 * written to remove. The parsing of the two JSON boxes happens in `toolFromDraft`, before
 * any request exists, so a missing brace cannot arrive through the same channel as a 409.
 */
export function ToolForm({ initial, onDone }: { initial?: Tool; onDone?: () => void } = {}) {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  // Seeded from the tool when editing, from the examples when registering. An edit form
  // showing the example config would offer to overwrite a working registration with a
  // sample the moment it is submitted.
  const editing = initial !== undefined;
  const seed = initial ? draftFromTool(initial) : null;
  const [kind, setKind] = useState<ToolKind>(seed?.kind ?? "http");
  const [name, setName] = useState(seed?.name ?? "");
  const [description, setDescription] = useState(seed?.description ?? "");
  const [inputSchema, setInputSchema] = useState(seed?.inputSchema ?? EXAMPLE_SCHEMA);
  const [config, setConfig] = useState(seed?.config ?? EXAMPLE_CONFIG);
  const [expression, setExpression] = useState(seed?.expression || EXAMPLE_EXPRESSION);
  const [enabled, setEnabled] = useState(seed?.enabled ?? true);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    // The button is disabled while a create is in flight; this is the same guard from the
    // other side, for the Enter key and for the click that lands in the same tick as the
    // one that started the request. Two creates from one intent means the second answers
    // 409 for a name the operator submitted once, which reads as the name being taken.
    if (pending) return;

    const built = toolFromDraft({
      kind,
      name,
      description,
      inputSchema,
      config,
      expression,
      enabled,
    });
    if (!built.ok) {
      setError(describeFailure(built.failure, t));
      return;
    }

    setPending(true);
    setError(null);
    try {
      if (initial) {
        // Named field by field rather than by removing `kind` from the built body. The API
        // refuses `kind` by name — a config belongs to a kind, and changing one under the
        // other leaves a row whose executor and whose configuration disagree — and listing
        // what an edit *may* carry is the version of that a reader can check.
        await api.patchTool(initial.id, {
          name: built.value.name,
          description: built.value.description,
          input_schema: built.value.input_schema,
          config: built.value.config,
          enabled: built.value.enabled,
        });
        onDone?.();
      } else {
        await api.createTool(built.value);
        // The two JSON boxes keep their contents on purpose: tools arrive in families, and
        // the next one usually differs from this one by a path. The name must be cleared —
        // it is the unique column, so leaving it is an invitation to a 409.
        setName("");
        setDescription("");
      }
      // The list is a server component; this is what re-renders it with the new row.
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <Card>
      <CardContent>
        <form onSubmit={submit} className="space-y-5">
          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-kind`}>{t("tools.kind")}</Label>
            <p className="text-xs text-muted-foreground">
              {kind === "http" ? t("tools.kindHttpHint") : t("tools.kindTransformHint")}
            </p>
            {/* First, and it decides the rest of the form: the two kinds share a name, a
                description and a switch, and share nothing else. Rendering both sets of fields
                and disabling one would leave an operator filling in boxes that are not part of
                the registration they are making. */}
            <Select
              value={kind}
              onValueChange={(value) => setKind(value as ToolKind)}
              // Fixed once the tool exists, and disabled rather than hidden so the operator
              // can see which kind they are editing. The API refuses a change by name.
              disabled={editing}
            >
              <SelectTrigger id={`${fieldId}-kind`} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="http">{t("tools.kindHttp")}</SelectItem>
                <SelectItem value="transform">{t("tools.kindTransform")}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            {/* Real labels rather than placeholders throughout: a placeholder disappears at
                the first keystroke and is not what a screen reader announces as the field's
                name. */}
            <Label htmlFor={`${fieldId}-name`}>{t("field.name")}</Label>
            <p className="text-xs text-muted-foreground">{t("tools.nameHint")}</p>
            <Input
              id={`${fieldId}-name`}
              className="font-mono"
              value={name}
              onChange={(event) => setName(event.target.value)}
              // The API's own pattern, so the browser refuses before the request does.
              pattern="[a-z0-9_]{1,64}"
              maxLength={64}
              required
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-description`}>{t("field.description")}</Label>
            <p className="text-xs text-muted-foreground">{t("tools.descriptionHint")}</p>
            <Textarea
              id={`${fieldId}-description`}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              rows={3}
              required
            />
          </div>

          {kind === "http" ? (
            <>
              <div className="space-y-2">
                <Label htmlFor={`${fieldId}-schema`}>{t("tools.inputSchemaLabel")}</Label>
                <Textarea
                  id={`${fieldId}-schema`}
                  className="font-mono text-xs"
                  value={inputSchema}
                  onChange={(event) => setInputSchema(event.target.value)}
                  rows={8}
                  spellCheck={false}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor={`${fieldId}-config`}>{t("tools.configLabel")}</Label>
                <p className="text-xs text-muted-foreground">{t("tools.configHint")}</p>
                <Textarea
                  id={`${fieldId}-config`}
                  className="font-mono text-xs"
                  value={config}
                  onChange={(event) => setConfig(event.target.value)}
                  rows={6}
                  spellCheck={false}
                />
              </div>
            </>
          ) : (
            <div className="space-y-2">
              <Label htmlFor={`${fieldId}-expression`}>{t("tools.expressionLabel")}</Label>
              {/* No input_schema box, and that absence is the design: the platform generates
                  the calling convention for this kind, so there is nothing here to write. */}
              <p className="text-xs text-muted-foreground">
                {t("tools.expressionHint", { shape: '{"data": …}' })}
              </p>
              <Textarea
                id={`${fieldId}-expression`}
                className="font-mono text-xs"
                value={expression}
                onChange={(event) => setExpression(event.target.value)}
                rows={4}
                spellCheck={false}
                required
              />
              <p className="text-xs text-muted-foreground">{t("tools.expressionChecked")}</p>
            </div>
          )}

          <div className="flex items-center gap-2">
            <Checkbox
              id={`${fieldId}-enabled`}
              checked={enabled}
              onCheckedChange={(value) => setEnabled(value === true)}
            />
            <Label htmlFor={`${fieldId}-enabled`} className="font-normal">
              {t("tools.enabledLabel")}
            </Label>
          </div>

          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}

          <Button type="submit" disabled={pending}>
            {pending
              ? editing
                ? t("common.saving")
                : t("common.creating")
              : editing
                ? t("common.save")
                : t("tools.create")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
