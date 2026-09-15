"use client";

import { AlertCircleIcon, CheckCircle2Icon, Loader2Icon, UploadIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { api } from "@/lib/api";

type DetectedVariable = {
  name: string;
  description?: string;
  default?: string;
  required: boolean;
  secret: boolean;
};

/**
 * Simple client-side regex extraction to discover declared variables and placeholders.
 */
function extractVariablesFromYaml(yamlText: string): DetectedVariable[] {
  const varsMap = new Map<string, DetectedVariable>();

  // 1. Check for variables block in YAML
  const variableBlockRegex = /-\s+name:\s*["']?([A-Za-z0-9_]+)["']?([\s\S]*?)(?=(?:-\s+name:|\n[a-z_]+:|$))/g;
  let match: RegExpExecArray | null;

  while ((match = variableBlockRegex.exec(yamlText)) !== null) {
    const varName = match[1];
    const block = match[2] || "";

    const descMatch = block.match(/description:\s*["']?([^"'\n\r]+)["']?/);
    const defaultMatch = block.match(/default:\s*["']?([^"'\n\r]+)["']?/);
    const requiredMatch = block.match(/required:\s*(true|false)/i);
    const secretMatch = block.match(/secret:\s*(true|false)/i);

    varsMap.set(varName, {
      name: varName,
      description: descMatch ? descMatch[1].trim() : undefined,
      default: defaultMatch ? defaultMatch[1].trim() : undefined,
      required: requiredMatch ? requiredMatch[1].toLowerCase() === "true" : true,
      secret: secretMatch ? secretMatch[1].toLowerCase() === "true" : false,
    });
  }

  // 2. Fallback: discover any ${VAR} placeholders that were not in the variables block
  const placeholderRegex = /\$\{([A-Za-z0-9_]+)\}/g;
  while ((match = placeholderRegex.exec(yamlText)) !== null) {
    const varName = match[1];
    if (!varsMap.has(varName)) {
      const isSecret = /token|secret|key|auth|password/i.test(varName);
      varsMap.set(varName, {
        name: varName,
        required: true,
        secret: isSecret,
      });
    }
  }

  return Array.from(varsMap.values());
}

export function ImportBlueprintDialog({
  initialYaml,
  triggerButton,
  open: controlledOpen,
  onOpenChange: controlledOnOpenChange,
}: {
  initialYaml?: string;
  triggerButton?: React.ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const router = useRouter();
  const fileInputId = useId();

  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const open = controlledOpen !== undefined ? controlledOpen : uncontrolledOpen;
  const setOpen = controlledOnOpenChange ?? setUncontrolledOpen;

  const [step, setStep] = useState<"yaml" | "variables">(initialYaml ? "variables" : "yaml");
  const [yamlContent, setYamlContent] = useState(initialYaml ?? "");
  const [variableValues, setVariableValues] = useState<Record<string, string>>(() => {
    if (!initialYaml) return {};
    const detected = extractVariablesFromYaml(initialYaml);
    const initial: Record<string, string> = {};
    for (const v of detected) {
      if (v.default !== undefined) {
        initial[v.name] = v.default;
      }
    }
    return initial;
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const detectedVariables = useMemo(
    () => extractVariablesFromYaml(yamlContent),
    [yamlContent],
  );

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      if (text) {
        setYamlContent(text);
        setError(null);
      }
    };
    reader.readAsText(file);
  };

  const handleNext = () => {
    if (!yamlContent.trim()) {
      setError(t("topology.importDialog.selectFile"));
      return;
    }
    setError(null);
    // Initialize default values for variables if not yet set
    const initialValues: Record<string, string> = { ...variableValues };
    for (const v of detectedVariables) {
      if (initialValues[v.name] === undefined && v.default !== undefined) {
        initialValues[v.name] = v.default;
      }
    }
    setVariableValues(initialValues);
    setStep("variables");
  };

  const handleSubmit = async () => {
    setSubmitting(true);
    setError(null);
    try {
      await api.importBlueprint({
        yaml: yamlContent,
        variable_values: variableValues,
      });
      setSuccess(true);
      setTimeout(() => {
        setOpen(false);
        router.refresh();
      }, 1200);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("topology.importDialog.error"));
    } finally {
      setSubmitting(false);
    }
  };

  const handleReset = () => {
    setStep(initialYaml ? "variables" : "yaml");
    setError(null);
    setSuccess(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) handleReset();
      }}
    >
      <DialogTrigger asChild>
        {triggerButton ?? (
          <Button type="button" variant="outline" size="sm">
            <UploadIcon className="size-4 mr-1.5" />
            {t("topology.importBlueprint")}
          </Button>
        )}
      </DialogTrigger>
      <DialogContent className="max-w-xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("topology.importDialog.title")}</DialogTitle>
          <DialogDescription>{t("topology.importDialog.desc")}</DialogDescription>
        </DialogHeader>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md bg-destructive/10 p-3 text-xs text-destructive"
          >
            <AlertCircleIcon className="size-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        {success && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-md bg-green-500/10 p-3 text-xs text-green-700 dark:text-green-400"
          >
            <CheckCircle2Icon className="size-4 shrink-0" />
            <span>{t("topology.importDialog.success")}</span>
          </div>
        )}

        {step === "yaml" ? (
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label htmlFor="yaml-input">{t("topology.importDialog.yamlTab")}</Label>
                <div>
                  <input
                    id={fileInputId}
                    type="file"
                    accept=".yaml,.yml,text/yaml"
                    className="hidden"
                    onChange={handleFileUpload}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={() => document.getElementById(fileInputId)?.click()}
                  >
                    <UploadIcon className="size-3.5 mr-1" />
                    {t("topology.importDialog.upload")}
                  </Button>
                </div>
              </div>
              <Textarea
                id="yaml-input"
                placeholder="Paste your blueprint.yaml content here..."
                rows={10}
                className="font-mono text-xs"
                value={yamlContent}
                onChange={(e) => {
                  setYamlContent(e.target.value);
                  setError(null);
                }}
              />
            </div>
            <DialogFooter>
              <Button type="button" onClick={handleNext}>
                {t("topology.importDialog.next")}
              </Button>
            </DialogFooter>
          </div>
        ) : (
          <div className="space-y-4 py-2">
            <div>
              <h4 className="text-sm font-medium">{t("topology.importDialog.variablesTitle")}</h4>
              <p className="text-xs text-muted-foreground">
                {t("topology.importDialog.variablesDesc")}
              </p>
            </div>

            {detectedVariables.length === 0 ? (
              <p className="rounded border border-dashed p-4 text-center text-xs text-muted-foreground">
                {t("topology.importDialog.noVariables")}
              </p>
            ) : (
              <div className="space-y-3">
                {detectedVariables.map((v) => (
                  <div key={v.name} className="space-y-1.5">
                    <div className="flex items-center gap-1.5">
                      <Label htmlFor={`var-${v.name}`} className="font-mono text-xs font-semibold">
                        {v.name}
                      </Label>
                      {v.required && (
                        <Badge variant="destructive" className="h-4 px-1 text-[10px]">
                          {t("topology.importDialog.required")}
                        </Badge>
                      )}
                      {v.secret && (
                        <Badge variant="secondary" className="h-4 px-1 text-[10px]">
                          {t("topology.importDialog.secret")}
                        </Badge>
                      )}
                    </div>
                    {v.description && (
                      <p className="text-[11px] text-muted-foreground">{v.description}</p>
                    )}
                    <Input
                      id={`var-${v.name}`}
                      type={v.secret ? "password" : "text"}
                      placeholder={v.default ? `Default: ${v.default}` : undefined}
                      value={variableValues[v.name] ?? ""}
                      onChange={(e) =>
                        setVariableValues({
                          ...variableValues,
                          [v.name]: e.target.value,
                        })
                      }
                      className="text-xs"
                    />
                  </div>
                ))}
              </div>
            )}

            <DialogFooter className="gap-2 sm:gap-0">
              {!initialYaml && (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setStep("yaml")}
                  disabled={submitting}
                >
                  {t("topology.importDialog.back")}
                </Button>
              )}
              <Button type="button" onClick={handleSubmit} disabled={submitting}>
                {submitting && <Loader2Icon className="size-4 animate-spin mr-1.5" />}
                {submitting
                  ? t("topology.importDialog.submitting")
                  : t("topology.importDialog.submit")}
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
