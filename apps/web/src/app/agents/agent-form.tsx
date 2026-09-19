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
import { api, type Agent, type ProviderCatalogue, type SubagentEntry } from "@/lib/api";
import { useCurrentMember } from "@/lib/use-current-member";
import {
  MAX_SUBAGENTS,
  aliasFromName,
  defaultModelFor,
  delegatableAgents,
  failureFrom,
  modelForProvider,
  modelsFor,
  providerChoice,
  unconfiguredLabel,
  type ProviderChoice,
} from "@/lib/forms";

type Tools = { id: string; name: string }[];

/** The catalogue the delegation picker chooses from, and everything it needs to decide. */
type Candidates = { id: string; name: string; status: string; subagents: SubagentEntry[] }[];

/** The arm of `ProviderChoice` that has something to render a form from. */
type UsableChoice = Extract<ProviderChoice, { usable: true }>;

/**
 * Register an agent — or explain why this deployment cannot yet register one.
 *
 * The split into two components is the `usable` branch made structural. The fields below
 * are meaningless without a provider to send them with, and a component that rendered them
 * anyway would hold a `provider` state with no honest value in it; putting the hooks on the
 * far side of the branch means the unusable case has no form state to be wrong about.
 */
export function AgentForm({
  tools,
  agents,
  providers,
  initial,
  onDone,
}: {
  tools: Tools;
  /** Every agent this deployment has, for the delegation picker to filter. */
  agents: Candidates;
  providers: ProviderCatalogue;
  /** The agent being edited, or absent when this is a registration. */
  initial?: Agent;
  /** Called after a successful edit, so the list can close the form it opened. */
  onDone?: () => void;
}) {
  const choice = providerChoice(providers);
  const { t } = useI18n();

  if (!choice.usable) {
    return (
      <Card role="status" className="border-amber-500/40 bg-amber-500/10">
        <CardContent className="space-y-2 text-sm">
          <p className="font-medium">{t("agents.noProvider")}</p>
          <p className="text-muted-foreground">
            {t("agents.noProviderWhy")}{" "}
            {choice.needs.length > 0
              ? t("agents.noProviderSet", { variables: choice.needs.join(" / ") })
              : t("agents.noProviderAtAll")}
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <AgentDraft
      tools={tools}
      agents={agents}
      catalogue={providers}
      choice={choice}
      initial={initial}
      onDone={onDone}
    />
  );
}

/**
 * The form itself.
 *
 * Through `api.createAgent` for the same reason the tool form goes through the client: the
 * refusals this form earns — 409 for a name already taken, 422 naming a `tool_id` that is
 * not registered — are sentences the API already wrote, and a hand-rolled `fetch` would show
 * them as the JSON they arrived in.
 */
function AgentDraft({
  tools,
  agents,
  catalogue,
  choice,
  initial,
  onDone,
}: {
  tools: Tools;
  agents: Candidates;
  catalogue: ProviderCatalogue;
  choice: UsableChoice;
  initial?: Agent;
  onDone?: () => void;
}) {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();
  const { canEditTopology } = useCurrentMember();

  // Seeded from the agent when there is one, and from this deployment's defaults when there
  // is not. The provider and model of an agent being edited are what it *has*, not what a new
  // one would get — an edit form pre-filled with a default is a form that changes something
  // nobody asked to change the moment it is submitted.
  const editing = initial !== undefined;
  const [name, setName] = useState(initial?.name ?? "");
  const [objective, setObjective] = useState(initial?.objective ?? "");
  const [provider, setProvider] = useState(initial?.provider ?? choice.provider);
  const [model, setModel] = useState(initial?.model ?? choice.model);
  const [selected, setSelected] = useState<string[]>(initial?.tool_ids ?? []);
  // A string, because the box is a box and the column is exact. Empty means "no ceiling",
  // which is distinct from a ceiling of zero — the API takes `null` for the first and `0`
  // for the second, and turning an empty box into `0` would stop the agent on its first run.
  const [cap, setCap] = useState(initial?.monthly_cap_cents ?? "");
  const [subagents, setSubagents] = useState<SubagentEntry[]>(initial?.subagents ?? []);
  // What the vendor said the last time somebody asked about the model in the box. Cleared
  // whenever the pair changes, because an answer about a different model is worse than none.
  const [probe, setProbe] = useState<{ ok: boolean; detail: string } | null>(null);
  const [probing, setProbing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  // Whether this agent is already somebody's subagent, read off the catalogue rather than
  // asked for: depth is 1, so an agent on the far side of anybody's delegation may not be
  // given delegations of its own. The API refuses it either way; this is what stops an
  // operator filling in a form to earn that refusal.
  const isSubagentOfSomebody =
    initial !== undefined &&
    agents.some((agent) =>
      agent.subagents.some((entry) => entry.subagent_id === initial.id),
    );
  const eligible = delegatableAgents(agents, {
    id: initial?.id,
    isSubagentOfSomebody,
  }).filter((agent) => !subagents.some((entry) => entry.subagent_id === agent.id));

  function addSubagent(agentId: string) {
    const chosen = agents.find((agent) => agent.id === agentId);
    if (!chosen) return;
    // The alias is suggested and not imposed: a name that reduces to nothing leaves the field
    // empty for the operator, because a generated `agent_1` is a word nobody chose appearing
    // in a prompt nobody reads.
    setSubagents((current) => [
      ...current,
      { subagent_id: agentId, alias: aliasFromName(chosen.name), task_hint: "" },
    ]);
  }

  function editSubagent(index: number, patch: Partial<SubagentEntry>) {
    setSubagents((current) =>
      current.map((entry, at) => (at === index ? { ...entry, ...patch } : entry)),
    );
  }

  function removeSubagent(index: number) {
    setSubagents((current) => current.filter((_, at) => at !== index));
  }

  function toggle(id: string) {
    setSelected((current) =>
      current.includes(id) ? current.filter((other) => other !== id) : [...current, id],
    );
  }

  async function tryModel() {
    if (probing) return;
    setProbing(true);
    setProbe(null);
    try {
      const answer = await api.probeModel(provider, model);
      setProbe({
        ok: answer.reachable,
        detail: answer.reachable ? t("agents.modelReachable") : (answer.detail ?? ""),
      });
    } catch (thrown) {
      // A 422 lands here: this deployment refusing before it spends anything. Shown in the
      // same place as the vendor's refusal, because to an operator both answer one question.
      setProbe({ ok: false, detail: describeFailure(failureFrom(thrown), t) });
    } finally {
      setProbing(false);
    }
  }

  function chooseProvider(next: string) {
    setProvider(next);
    setProbe(null);
    // The model box follows the provider, on the rule in `modelForProvider` rather than on
    // one written here: leaving the previous provider's identifier in the box is a 201
    // followed by a run that fails on a model the new provider has never heard of.
    setModel((current) => modelForProvider(catalogue, next, current));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    // Same guard as the tool form: without it a second click creates a second agent, or
    // earns a 409 for a name that was submitted once.
    if (pending) return;

    setPending(true);
    setError(null);
    try {
      // Trimmed here rather than in a helper: `name` and `objective` are only checked for
      // being non-empty, so a pasted trailing newline is accepted and then reappears in the
      // system prompt.
      const body = {
        name: name.trim(),
        objective: objective.trim(),
        // Sent rather than omitted even when they match what the operator was shown. The
        // API's own defaults are literals in its source, not this deployment's settings, so
        // omitting the pair asks for whichever provider that literal names — which need not
        // be one this deployment has a key for.
        provider,
        // A box holding only spaces passes `required` and would be stored as a model no
        // provider offers; the default the operator was already looking at is the closer
        // answer to what they meant.
        model: model.trim() || defaultModelFor(catalogue, provider),
        tool_ids: selected,
        subagents,
        monthly_cap_cents: cap.trim() === "" ? null : cap.trim(),
      };

      if (initial) {
        // Every field, not only the changed ones. The API merges a patch over the stored row
        // and validates the result, so sending the whole form is both correct and simpler
        // than diffing — and `knowledge_base_ids`, which this form does not offer, is left
        // out and therefore left alone.
        await api.patchAgent(initial.id, body);
        onDone?.();
      } else {
        await api.createAgent(body);
        setName("");
        setObjective("");
        setProvider(choice.provider);
        setModel(choice.model);
        setSelected([]);
        setSubagents([]);
        setCap("");
      }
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
            <Label htmlFor={`${fieldId}-name`}>{t("field.name")}</Label>
            <Input
              id={`${fieldId}-name`}
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-objective`}>{t("field.objective")}</Label>
            <p className="text-xs text-muted-foreground">{t("agents.objectiveHint")}</p>
            <Textarea
              id={`${fieldId}-objective`}
              value={objective}
              onChange={(event) => setObjective(event.target.value)}
              rows={4}
              disabled={!canEditTopology || pending}
              required
            />
          </div>

          <div className="grid gap-5 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor={`${fieldId}-provider`}>{t("agents.provider")}</Label>
              <Select value={provider} onValueChange={chooseProvider}>
                <SelectTrigger id={`${fieldId}-provider`} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {choice.configured.map((entry) => (
                    <SelectItem key={entry.name} value={entry.name}>
                      {entry.name}
                    </SelectItem>
                  ))}
                  {/* Disabled rather than absent: the API lists these on purpose, and an
                      operator who cannot find Anthropic in a shorter list has nowhere to read
                      why. */}
                  {choice.unconfigured.map((entry) => (
                    <SelectItem key={entry.name} value={entry.name} disabled>
                      {unconfiguredLabel(entry)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {choice.unconfigured.length > 0 && (
                <p className="text-xs text-muted-foreground">{t("agents.unconfiguredHint")}</p>
              )}
            </div>

            <div className="space-y-2">
              <Label htmlFor={`${fieldId}-model`}>{t("agents.model")}</Label>
              {/* A select, not a text box, and that is the whole point of the catalogue: a
                  typed model belonging to another provider used to be accepted with a 201 and
                  found as a 404 inside a worker minutes later. The API refuses that pairing
                  now as well — this is the half that stops the interface from offering it. */}
              <Select
                value={model}
                onValueChange={(value) => {
                  setModel(value);
                  setProbe(null);
                }}
              >
                <SelectTrigger id={`${fieldId}-model`} className="w-full font-mono">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {modelsFor(catalogue, provider).map((name) => (
                    <SelectItem key={name} value={name} className="font-mono">
                      {name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <div className="flex flex-wrap items-center gap-2">
                {/* On demand, never on load. A probe is a paid request, and probing every
                    model of every provider each time this form renders would be slow and
                    would be a bill — against a mistake that is rare and cheap to check once.
                    The API asks the same question on save; this is the half that lets an
                    operator find out before they have written the rest of the form. */}
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={tryModel}
                  disabled={probing}
                >
                  {probing ? t("agents.modelTesting") : t("agents.modelTest")}
                </Button>
                {probe && (
                  <span
                    className={`text-xs ${probe.ok ? "text-muted-foreground" : "text-destructive"}`}
                  >
                    {probe.detail}
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground">{t("agents.modelHint")}</p>
              <p className="text-xs text-muted-foreground">{t("agents.modelTestHint")}</p>
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-cap`}>{t("agents.monthlyCap")}</Label>
            <p className="text-xs text-muted-foreground">{t("agents.monthlyCapHint")}</p>
            <Input
              id={`${fieldId}-cap`}
              type="number"
              min="0"
              step="0.0001"
              className="font-mono tabular-nums"
              value={cap}
              onChange={(event) => setCap(event.target.value)}
            />
          </div>

          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t("nav.tools")}</legend>
            {tools.length === 0 && (
              <p className="text-xs text-muted-foreground">{t("agents.noToolsHint")}</p>
            )}
            {tools.map((tool) => (
              <div key={tool.id} className="flex items-center gap-2">
                <Checkbox
                  id={`${fieldId}-tool-${tool.id}`}
                  checked={selected.includes(tool.id)}
                  onCheckedChange={() => toggle(tool.id)}
                />
                <Label
                  htmlFor={`${fieldId}-tool-${tool.id}`}
                  className="font-mono font-normal"
                >
                  {tool.name}
                </Label>
              </div>
            ))}
          </fieldset>

          <fieldset className="space-y-3">
            <legend className="text-sm font-medium">{t("agents.subagents")}</legend>
            <p className="text-xs text-muted-foreground">{t("agents.subagentsHint")}</p>

            {subagents.map((entry, index) => {
              const named = agents.find((agent) => agent.id === entry.subagent_id);
              return (
                <div key={entry.subagent_id} className="space-y-2 rounded-md border p-3">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium">{named?.name ?? entry.subagent_id}</span>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="ml-auto"
                      onClick={() => removeSubagent(index)}
                    >
                      {t("agents.subagentsRemove")}
                    </Button>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor={`${fieldId}-alias-${index}`}>
                      {t("agents.subagentAlias")}
                    </Label>
                    <Input
                      id={`${fieldId}-alias-${index}`}
                      className="font-mono"
                      value={entry.alias}
                      onChange={(event) => editSubagent(index, { alias: event.target.value })}
                      // The API pattern, so the browser refuses before the request does.
                      pattern="[a-z0-9_]{1,32}"
                      maxLength={32}
                      required
                    />
                    <p className="text-xs text-muted-foreground">
                      {t("agents.subagentAliasHint")}
                    </p>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor={`${fieldId}-hint-${index}`}>
                      {t("agents.subagentTaskHint")}
                    </Label>
                    <Textarea
                      id={`${fieldId}-hint-${index}`}
                      value={entry.task_hint}
                      onChange={(event) => editSubagent(index, { task_hint: event.target.value })}
                      rows={2}
                      required
                    />
                    <p className="text-xs text-muted-foreground">
                      {t("agents.subagentTaskHintHint")}
                    </p>
                  </div>
                </div>
              );
            })}

            {isSubagentOfSomebody ? (
              <p className="text-xs text-muted-foreground">{t("agents.subagentsIsSubagent")}</p>
            ) : subagents.length >= MAX_SUBAGENTS ? (
              <p className="text-xs text-muted-foreground">{t("agents.subagentsFull")}</p>
            ) : eligible.length === 0 ? (
              <p className="text-xs text-muted-foreground">{t("agents.subagentsEmpty")}</p>
            ) : (
              <Select value="" onValueChange={addSubagent}>
                <SelectTrigger className="w-full">
                  <SelectValue placeholder={t("agents.subagentsAdd")} />
                </SelectTrigger>
                <SelectContent>
                  {eligible.map((agent) => (
                    <SelectItem key={agent.id} value={agent.id}>
                      {agent.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </fieldset>

          <p className="text-xs text-muted-foreground">{t("agents.defaultsNote")}</p>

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
                : t("agents.create")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
