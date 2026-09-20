import React from "react";

function renderInlineFormatting(text: string): React.ReactNode {
  const parts = text.split(/(\*\*.*?\*\*|`.*?`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={index} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code key={index} className="rounded bg-muted px-1 py-0.5 font-mono text-xs">
          {part.slice(1, -1)}
        </code>
      );
    }
    return part;
  });
}

function renderCodeBlock(key: string, lines: string[]): React.ReactNode {
  return (
    <pre
      key={key}
      className="my-2 overflow-x-auto rounded border bg-muted/60 p-2.5 font-mono text-xs text-foreground"
    >
      <code>{lines.join("\n")}</code>
    </pre>
  );
}

function cleanRawContent(text: string): string {
  const trimmed = text.trim();
  if (
    (trimmed.startsWith("[{'type':") || trimmed.startsWith('[{"type":')) &&
    trimmed.endsWith("]")
  ) {
    const matches =
      trimmed.match(/'text':\s*'((?:[^'\\]|\\.)*)'/g) ||
      trimmed.match(/"text":\s*"((?:[^"\\]|\\.)*)"/g);
    if (matches && matches.length > 0) {
      return matches
        .map((m) => {
          const inner = m.replace(/^['"]text['"]:\s*['"]/, "").slice(0, -1);
          return inner.replace(/\\n/g, "\n").replace(/\\'/g, "'").replace(/\\"/g, '"');
        })
        .join("\n\n");
    }
  }
  return text;
}

/** Formats simple markdown into JSX elements (paragraphs, code blocks, bold text, lists). */
export function renderMarkdown(content: string): React.ReactNode {
  const cleaned = cleanRawContent(content);
  const lines = cleaned.split("\n");
  const nodes: React.ReactNode[] = [];
  let inCodeBlock = false;
  let codeBlockLines: string[] = [];

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    if (line.startsWith("```")) {
      if (inCodeBlock) {
        inCodeBlock = false;
        nodes.push(renderCodeBlock(`code-${i}`, codeBlockLines));
        codeBlockLines = [];
      } else {
        inCodeBlock = true;
        codeBlockLines = [];
      }
      continue;
    }

    if (inCodeBlock) {
      codeBlockLines.push(line);
      continue;
    }

    if (line.startsWith("- ") || line.startsWith("* ")) {
      nodes.push(
        <li key={`li-${i}`} className="ml-4 list-disc text-sm">
          {renderInlineFormatting(line.slice(2))}
        </li>,
      );
      continue;
    }

    if (!line.trim()) {
      nodes.push(<div key={`space-${i}`} className="h-2" />);
      continue;
    }

    nodes.push(
      <p key={`p-${i}`} className="text-sm leading-relaxed">
        {renderInlineFormatting(line)}
      </p>,
    );
  }

  if (inCodeBlock && codeBlockLines.length > 0) {
    nodes.push(renderCodeBlock("code-unclosed", codeBlockLines));
  }

  return nodes;
}
