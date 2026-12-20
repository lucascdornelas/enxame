"use client";

import {
  ArrowRightIcon,
  ClockIcon,
  EyeIcon,
  HeadsetIcon,
  LandmarkIcon,
  SparklesIcon,
  TerminalIcon,
  TrendingUpIcon,
  UsersIcon,
} from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useI18n } from "@/i18n/context";
import type { TemplateSummary } from "@/lib/api";

function categoryIcon(category: string) {
  const cat = category.toLowerCase();
  if (cat.includes("venda") || cat.includes("sale")) {
    return <TrendingUpIcon className="size-4 text-emerald-500" />;
  }
  if (cat.includes("atendimento") || cat.includes("support")) {
    return <HeadsetIcon className="size-4 text-sky-500" />;
  }
  if (cat.includes("finance") || cat.includes("fiscal")) {
    return <LandmarkIcon className="size-4 text-amber-500" />;
  }
  if (cat.includes("devops") || cat.includes("sre") || cat.includes("tec")) {
    return <TerminalIcon className="size-4 text-indigo-500" />;
  }
  if (cat.includes("rh") || cat.includes("people") || cat.includes("colaborador")) {
    return <UsersIcon className="size-4 text-rose-500" />;
  }
  return <SparklesIcon className="size-4 text-purple-500" />;
}

function difficultyVariant(difficulty: string): "default" | "secondary" | "outline" | "destructive" {
  const diff = difficulty.toLowerCase();
  if (diff.includes("iniciante") || diff.includes("beginner")) return "secondary";
  if (diff.includes("intermedi") || diff.includes("intermediate")) return "outline";
  return "default";
}

export function TemplateCard({
  template,
  onPreview,
  onUse,
}: {
  template: TemplateSummary;
  onPreview: (template: TemplateSummary) => void;
  onUse: (template: TemplateSummary) => void;
}) {
  const { t } = useI18n();

  return (
    <Card className="flex flex-col justify-between transition-all duration-200 hover:border-foreground/30 hover:shadow-sm">
      <CardHeader className="space-y-3 pb-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="flex size-7 items-center justify-center rounded-md border bg-muted/50">
              {categoryIcon(template.category)}
            </span>
            <Badge variant="outline" className="font-normal text-xs">
              {template.category}
            </Badge>
          </div>
          <div className="flex items-center gap-1.5">
            <Badge
              variant={difficultyVariant(template.difficulty)}
              className="text-[11px] font-normal"
            >
              {template.difficulty}
            </Badge>
            <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
              <ClockIcon className="size-3" />
              {template.estimated_setup_time}
            </span>
          </div>
        </div>

        <div className="space-y-1">
          <CardTitle className="text-base font-semibold leading-tight line-clamp-1">
            {template.title}
          </CardTitle>
          <CardDescription className="text-xs line-clamp-2 leading-relaxed">
            {template.summary}
          </CardDescription>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 pb-4">
        {/* ROI highlight callout */}
        {template.roi_highlight && (
          <div className="flex items-start gap-2 rounded-md bg-amber-500/10 p-2 text-[11px] text-amber-900 dark:text-amber-200">
            <SparklesIcon className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400 mt-0.5" />
            <span className="line-clamp-2 leading-snug">{template.roi_highlight}</span>
          </div>
        )}

        {/* Required Integrations */}
        {template.required_integrations.length > 0 && (
          <div className="flex flex-wrap items-center gap-1">
            {template.required_integrations.map((item) => (
              <Badge
                key={item}
                variant="secondary"
                className="h-5 px-1.5 text-[10px] font-mono text-muted-foreground"
              >
                {item}
              </Badge>
            ))}
          </div>
        )}
      </CardContent>

      <CardFooter className="flex-col gap-2 border-t pt-3">
        <div className="flex w-full gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="flex-1 text-xs gap-1"
            onClick={() => onPreview(template)}
          >
            <EyeIcon className="size-3.5" />
            {t("templates.viewDetails")}
          </Button>
          <Button
            type="button"
            size="sm"
            className="flex-1 text-xs gap-1"
            onClick={() => onUse(template)}
          >
            <SparklesIcon className="size-3.5" />
            {t("templates.useTemplate")}
            <ArrowRightIcon className="size-3" />
          </Button>
        </div>
        <Button
          type="button"
          asChild
          variant="secondary"
          size="sm"
          className="w-full text-xs gap-1.5"
        >
          <Link href={`/architect?template=${encodeURIComponent(template.slug)}`}>
            <SparklesIcon className="size-3.5 text-primary" />
            {t("templates.customizeWithAi")}
          </Link>
        </Button>
      </CardFooter>
    </Card>
  );
}
