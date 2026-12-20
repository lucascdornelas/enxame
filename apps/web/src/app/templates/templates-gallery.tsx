"use client";

import {
  FilterIcon,
  HeadsetIcon,
  LandmarkIcon,
  SearchIcon,
  SparklesIcon,
  TerminalIcon,
  TrendingUpIcon,
  UsersIcon,
} from "lucide-react";
import { useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useI18n } from "@/i18n/context";
import { api, type TemplateSummary } from "@/lib/api";
import { ImportBlueprintDialog } from "../topology/import-blueprint-dialog";
import { TemplateCard } from "./template-card";
import { TemplatePreviewDialog } from "./template-preview-dialog";

const CATEGORIES = [
  { id: "all", labelKey: "templates.category.all", icon: SparklesIcon },
  { id: "Vendas", labelKey: "templates.category.sales", icon: TrendingUpIcon },
  { id: "Atendimento", labelKey: "templates.category.support", icon: HeadsetIcon },
  { id: "Financeiro", labelKey: "templates.category.finance", icon: LandmarkIcon },
  { id: "DevOps", labelKey: "templates.category.devops", icon: TerminalIcon },
  { id: "RH", labelKey: "templates.category.hr", icon: UsersIcon },
] as const;

export function TemplatesGallery({
  initialTemplates,
}: {
  initialTemplates: TemplateSummary[];
}) {
  const { t } = useI18n();

  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [previewTemplate, setPreviewTemplate] = useState<TemplateSummary | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);

  // 1-Click Provisioning state: opens the atomic import dialog with template YAML
  const [importDialogOpen, setImportDialogOpen] = useState(false);
  const [importYaml, setImportYaml] = useState<string>("");

  const filteredTemplates = useMemo(() => {
    return initialTemplates.filter((item) => {
      // Category check
      if (
        selectedCategory !== "all" &&
        item.category.toLowerCase() !== selectedCategory.toLowerCase()
      ) {
        return false;
      }

      // Search query check
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase();
        const matches =
          item.title.toLowerCase().includes(query) ||
          item.summary.toLowerCase().includes(query) ||
          item.category.toLowerCase().includes(query) ||
          item.tags.some((tag) => tag.toLowerCase().includes(query)) ||
          item.required_integrations.some((i) => i.toLowerCase().includes(query));
        if (!matches) return false;
      }

      return true;
    });
  }, [initialTemplates, selectedCategory, searchQuery]);

  const handleOpenPreview = (template: TemplateSummary) => {
    setPreviewTemplate(template);
    setPreviewOpen(true);
  };

  const handleUseTemplate = async (template: TemplateSummary) => {
    try {
      const detail = await api.getTemplate(template.slug);
      setImportYaml(detail.raw_yaml);
      setImportDialogOpen(true);
    } catch {
      // Fallback
    }
  };

  return (
    <div className="space-y-6">
      {/* Category filters and search input bar */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          {CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            const isSelected = selectedCategory === cat.id;
            return (
              <Button
                key={cat.id}
                type="button"
                variant={isSelected ? "default" : "outline"}
                size="sm"
                className="h-8 text-xs gap-1.5 rounded-full"
                onClick={() => setSelectedCategory(cat.id)}
              >
                <Icon className="size-3.5" />
                {t(cat.labelKey)}
              </Button>
            );
          })}
        </div>

        <div className="relative w-full sm:w-72">
          <SearchIcon className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input
            type="search"
            placeholder={t("templates.searchPlaceholder")}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="h-8 pl-8 text-xs"
          />
        </div>
      </div>

      {/* Templates grid */}
      {filteredTemplates.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredTemplates.map((template) => (
            <TemplateCard
              key={template.slug}
              template={template}
              onPreview={handleOpenPreview}
              onUse={handleUseTemplate}
            />
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center rounded-lg border border-dashed p-12 text-center">
          <FilterIcon className="size-8 text-muted-foreground/50 mb-2" />
          <h3 className="text-sm font-semibold">{t("templates.empty")}</h3>
          <p className="mt-1 text-xs text-muted-foreground">
            {t("templates.emptyDesc")}
          </p>
          {(selectedCategory !== "all" || searchQuery) && (
            <Button
              type="button"
              variant="outline"
              size="xs"
              className="mt-4"
              onClick={() => {
                setSelectedCategory("all");
                setSearchQuery("");
              }}
            >
              {t("templates.resetFilters")}
            </Button>
          )}
        </div>
      )}

      {/* Preview Dialog */}
      <TemplatePreviewDialog
        template={previewTemplate}
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        onUseTemplate={handleUseTemplate}
      />

      {/* 1-Click Provisioning Dialog (Atomic Import Assistant) */}
      <ImportBlueprintDialog
        key={importYaml || "blueprint-import"}
        initialYaml={importYaml}
        open={importDialogOpen}
        onOpenChange={setImportDialogOpen}
      />
    </div>
  );
}
