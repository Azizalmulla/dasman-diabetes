"use client";

type StructuredResponse = {
  response_kind?: string;
  title?: string | null;
  summary?: string | null;
  blocks?: StructuredBlock[];
  recommendation?: { label?: string | null; text?: string | null } | null;
  next_move?: string | null;
};

type StructuredBlock = {
  type?: string;
  title?: string | null;
  text?: string | null;
  verdict?: string | null;
  why?: string | null;
  risk?: string | null;
  score?: string | number | null;
  novelty_score?: string | number | null;
  feasibility_score?: string | number | null;
  testability_score?: string | number | null;
  dasman_fit_score?: string | number | null;
  mechanism?: string | null;
  falsification_test?: string | null;
  validation_path?: string | null;
  visible_finding?: string | null;
  confidence?: string | null;
  cannot_infer?: string | null;
  research_relevance?: string | null;
  useful_metadata?: string | null;
  suggested_fix?: string | null;
  items?: string[];
};

type SanitizedFallback = {
  paragraphs: string[];
  cards: Array<{ title: string; fields: Array<{ label: string; value: string }> }>;
};

export function StructuredResponseRenderer({ content }: { content: string }) {
  const structured = parseStructuredResponse(content);
  if (structured) {
    return <StructuredResponseView response={structured} />;
  }

  if (looksLikeIncompleteJson(content)) {
    return <p className="text-[15px] text-text-secondary">Composing structured answer…</p>;
  }

  const fallback = sanitizeFallback(content);
  return <FallbackResponseView fallback={fallback} />;
}

function StructuredResponseView({ response }: { response: StructuredResponse }) {
  const blocks = Array.isArray(response.blocks) ? response.blocks.slice(0, 8) : [];
  return (
    <div className="space-y-4">
      {response.title ? (
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
            {labelForKind(response.response_kind)}
          </p>
          <p className="mt-1 text-lg font-semibold tracking-[-0.01em] text-text">
            {cleanInline(response.title)}
          </p>
        </div>
      ) : null}
      {response.summary ? (
        <p className="text-[15px] leading-7 text-text">{cleanInline(response.summary)}</p>
      ) : null}
      {blocks.length ? (
        <div className="grid gap-3">
          {blocks.map((block, index) => (
            <ResponseBlockCard key={`${block.type ?? "block"}-${index}`} block={block} />
          ))}
        </div>
      ) : null}
      {response.recommendation?.text ? (
        <div className="rounded-2xl border border-accent/25 bg-accent/10 px-4 py-3">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent">
            {cleanInline(response.recommendation.label || "Recommendation")}
          </p>
          <p className="mt-1 text-sm font-medium leading-6 text-text">
            {cleanInline(response.recommendation.text)}
          </p>
        </div>
      ) : null}
      {response.next_move ? (
        <div className="flex gap-3 rounded-2xl border border-line bg-surface/70 px-4 py-3">
          <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-accent" />
          <p className="text-sm leading-6 text-text-secondary">
            <span className="font-semibold text-text">Next move: </span>
            {cleanInline(response.next_move)}
          </p>
        </div>
      ) : null}
    </div>
  );
}

function ResponseBlockCard({ block }: { block: StructuredBlock }) {
  const kind = block.type ?? "text";
  const accentClass =
    kind === "issue_card"
      ? "border-l-danger/70"
      : kind === "candidate_card" || kind === "comparison_card"
        ? "border-l-accent"
        : "border-l-text-muted/60";
  const details = blockDetails(block);

  return (
    <section className={`rounded-2xl border border-line border-l-4 ${accentClass} bg-surface/60 p-4`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-text-muted">
            {cardLabel(kind)}
          </p>
          {block.title ? (
            <h3 className="mt-1 text-base font-semibold tracking-[-0.01em] text-text">
              {cleanInline(block.title)}
            </h3>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-2">
          {block.verdict ? <Badge>{cleanInline(block.verdict)}</Badge> : null}
          {scoreBadges(block).map((badge) => (
            <Badge key={badge}>{badge}</Badge>
          ))}
        </div>
      </div>
      {block.text ? <p className="mt-3 text-sm leading-6 text-text-secondary">{cleanInline(block.text)}</p> : null}
      {details.length ? (
        <div className="mt-3 grid gap-2">
          {details.map((detail) => (
            <div key={detail.label}>
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-text-muted">
                {detail.label}
              </p>
              <p className="mt-0.5 text-sm leading-6 text-text-secondary">{cleanInline(detail.value)}</p>
            </div>
          ))}
        </div>
      ) : null}
      {Array.isArray(block.items) && block.items.length ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {block.items.slice(0, 6).map((item) => (
            <span
              key={item}
              className="rounded-full border border-line bg-card px-3 py-1 text-xs text-text-secondary"
            >
              {cleanInline(item)}
            </span>
          ))}
        </div>
      ) : null}
    </section>
  );
}

function FallbackResponseView({ fallback }: { fallback: SanitizedFallback }) {
  if (!fallback.paragraphs.length && !fallback.cards.length) {
    return <p className="text-[15px] text-text-secondary">No answer content returned.</p>;
  }
  return (
    <div className="space-y-4">
      {fallback.paragraphs.map((paragraph, index) => (
        <p key={`${paragraph}-${index}`} className="text-[15px] leading-7 text-text">
          {paragraph}
        </p>
      ))}
      {fallback.cards.length ? (
        <div className="grid gap-3">
          {fallback.cards.map((card, index) => (
            <section key={`${card.title}-${index}`} className="rounded-2xl border border-line bg-surface/60 p-4">
              <p className="text-sm font-semibold text-text">{card.title}</p>
              <div className="mt-3 grid gap-2">
                {card.fields.map((field) => (
                  <div key={field.label}>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-text-muted">
                      {field.label}
                    </p>
                    <p className="mt-0.5 text-sm leading-6 text-text-secondary">{field.value}</p>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function parseStructuredResponse(content: string): StructuredResponse | null {
  const text = stripJsonFence(content.trim());
  if (!text.startsWith("{")) return null;
  try {
    const parsed = JSON.parse(text) as StructuredResponse;
    if (!parsed || typeof parsed !== "object") return null;
    if (!("response_kind" in parsed) && !("blocks" in parsed) && !("summary" in parsed)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function sanitizeFallback(content: string): SanitizedFallback {
  const lines = content.split(/\r?\n/);
  const paragraphs: string[] = [];
  const tableRows: string[][] = [];
  let bulletCount = 0;

  for (const rawLine of lines) {
    let line = rawLine.trim();
    if (!line) continue;
    if (/^[-*_]{3,}$/.test(line)) continue;
    if (/^\|?\s*:?-{2,}:?\s*\|/.test(line)) continue;
    line = line.replace(/^#{1,6}\s+/, "");
    line = line.replace(/^>\s?/, "");

    if (line.includes("|") && line.split("|").length >= 3) {
      const cells = line
        .replace(/^\||\|$/g, "")
        .split("|")
        .map((cell) => cleanInline(cell))
        .filter(Boolean);
      if (cells.length >= 2) {
        tableRows.push(cells);
        continue;
      }
    }

    if (/^([-*+]|\d+[.)])\s+/.test(line)) {
      bulletCount += 1;
      if (bulletCount > 6) continue;
      line = line.replace(/^([-*+]|\d+[.)])\s+/, "");
    }
    paragraphs.push(cleanInline(line));
  }

  return {
    paragraphs: collapseParagraphs(paragraphs).slice(0, 6),
    cards: tableRowsToCards(tableRows).slice(0, 4),
  };
}

function tableRowsToCards(rows: string[][]) {
  if (rows.length < 2) return [];
  const [headers, ...bodyRows] = rows;
  if (headers.length < 2) return [];
  return bodyRows.map((row) => ({
    title: row[0] || "Item",
    fields: headers.slice(1).map((header, index) => ({
      label: header || `Field ${index + 1}`,
      value: row[index + 1] || "",
    })),
  }));
}

function blockDetails(block: StructuredBlock) {
  return [
    { label: "Why", value: block.why },
    { label: "Visible Finding", value: block.visible_finding },
    { label: "Confidence", value: block.confidence },
    { label: "Cannot Infer", value: block.cannot_infer },
    { label: "Research Relevance", value: block.research_relevance },
    { label: "Useful Metadata", value: block.useful_metadata },
    { label: "Mechanism", value: block.mechanism },
    { label: "Risk", value: block.risk },
    { label: "Falsification Test", value: block.falsification_test },
    { label: "Validation Path", value: block.validation_path },
    { label: "Suggested Fix", value: block.suggested_fix },
  ].filter((item): item is { label: string; value: string } => Boolean(item.value));
}

function scoreBadges(block: StructuredBlock) {
  const badges = [
    scoreBadge("Score", block.score),
    scoreBadge("Novelty", block.novelty_score),
    scoreBadge("Feasibility", block.feasibility_score),
    scoreBadge("Testability", block.testability_score),
    scoreBadge("Dasman fit", block.dasman_fit_score),
  ];
  return badges.filter((badge): badge is string => Boolean(badge));
}

function scoreBadge(label: string, value: string | number | null | undefined) {
  if (value === undefined || value === null || value === "") return null;
  return `${label} ${cleanInline(String(value))}`;
}

function collapseParagraphs(lines: string[]) {
  const output: string[] = [];
  for (const line of lines) {
    if (!line) continue;
    output.push(line);
  }
  return output;
}

function stripJsonFence(content: string) {
  return content.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/i, "");
}

function looksLikeIncompleteJson(content: string) {
  const text = stripJsonFence(content.trim());
  return text.startsWith("{") || text.startsWith("[");
}

function cleanInline(value: string) {
  return value
    .replace(/\*\*(.*?)\*\*/g, "$1")
    .replace(/__(.*?)__/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/^>\s?/gm, "")
    .replace(/^#{1,6}\s+/gm, "")
    .trim();
}

function labelForKind(kind?: string) {
  if (kind === "strategic_preflight") return "Strategic preflight";
  if (kind === "quick_answer") return "Quick answer";
  if (kind === "brainstorm") return "Brainstorm";
  if (kind === "wild_testable") return "Wild but testable";
  if (kind === "critique") return "Critique";
  if (kind === "image_pdf_dataset_chat") return "Attachment chat";
  return "Research chat";
}

function cardLabel(type: string) {
  if (type === "comparison_card") return "Comparison";
  if (type === "candidate_card") return "Candidate";
  if (type === "issue_card") return "Issue";
  if (type === "observation_card") return "Observation";
  if (type === "score_card") return "Score";
  return "Note";
}

function Badge({ children }: { children: string }) {
  return (
    <span className="rounded-full border border-line bg-card px-3 py-1 text-xs font-semibold text-text-secondary">
      {children}
    </span>
  );
}
