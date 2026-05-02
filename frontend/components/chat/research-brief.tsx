import type { ReactNode } from "react";

import type { AgentRun } from "@/lib/api";

type JsonMap = Record<string, unknown>;

type BriefSection = {
  title: string;
  body?: string | null;
  items?: Array<string | JsonMap>;
  defaultOpen?: boolean;
};

const SUPPORTED_MODES = new Set(["discovery", "novelty", "experiment", "report"]);

export function ResearchBrief({ run }: { run: AgentRun }) {
  const output = finalOutput(run);
  if (!output || !SUPPORTED_MODES.has(run.mode)) {
    return null;
  }

  const brief = briefForRun(run.mode, output);
  if (!brief) return null;

  if (run.mode === "discovery" && record(output.discovery_execution_brief)) {
    return <DiscoveryExecutionBrief output={output} />;
  }

  return (
    <div className="rounded-3xl border border-border bg-white p-6 shadow-sm">
      <div className="border-b border-border pb-5">
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-text-muted">
          Research Brief
        </p>
        <h2 className="mt-2 text-2xl font-semibold leading-tight text-text">{brief.title}</h2>
        {brief.subtitle ? (
          <p className="mt-3 max-w-2xl text-[15px] leading-7 text-text-secondary">
            {brief.subtitle}
          </p>
        ) : null}
      </div>

      <div className="divide-y divide-border">
        {brief.sections.map((section) => (
          <BriefSectionView key={section.title} section={section} />
        ))}
      </div>

      {brief.details.length ? (
        <details className="mt-5 rounded-2xl border border-border bg-slate-50 p-4">
          <summary className="cursor-pointer text-sm font-medium text-text">
            Sources and Technical Details
          </summary>
          <div className="mt-4 space-y-4 text-sm text-text-secondary">
            {brief.details.map((section) => (
              <BriefDetailSection key={section.title} section={section} />
            ))}
          </div>
        </details>
      ) : null}
    </div>
  );
}

export function DiscoveryExecutionBrief({ output }: { output: JsonMap }) {
  const brief = record(output.discovery_execution_brief);
  const title = text(brief.research_thesis) || "Discovery Execution Brief";
  const collapsedSections = [
    {
      title: "AI / Data Science Plan",
      content: <FieldGrid value={record(brief.ai_data_science_plan)} />,
    },
    {
      title: "Scientific Rigor Panel",
      content: <FieldGrid value={record(brief.scientific_rigor_panel)} />,
    },
    {
      title: "Clinical Translation Pathway",
      content: <FieldGrid value={record(brief.clinical_translation_pathway)} />,
    },
    {
      title: "Execution Roadmap",
      content: <FieldGrid value={record(brief.execution_roadmap)} />,
    },
    {
      title: "Dasman Feasibility",
      content: <FieldGrid value={record(brief.dasman_feasibility)} />,
    },
    {
      title: "Limitations",
      content: <PlainList items={list(brief.limitations)} />,
    },
    {
      title: "Exportable Outputs",
      content: <PlainList items={list(brief.exportable_outputs)} />,
    },
  ];

  return (
    <div className="rounded-3xl border border-border bg-white p-6 shadow-sm">
      <div className="border-b border-border pb-5">
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-text-muted">
          Discovery Execution Brief
        </p>
        <h2 className="mt-2 text-2xl font-semibold leading-tight text-text">
          {shortTitle(title)}
        </h2>
        {text(brief.key_takeaway) ? (
          <p className="mt-3 text-[15px] leading-7 text-text-secondary">
            {text(brief.key_takeaway)}
          </p>
        ) : null}
      </div>

      <div className="divide-y divide-border">
        <ExecutionSection title="Executive Research Thesis" defaultOpen>
          <p className="text-[15px] leading-7 text-text-secondary">{text(brief.research_thesis)}</p>
        </ExecutionSection>

        <ExecutionSection title="Why This Matters for Dasman and the GCC" defaultOpen>
          <p className="text-[15px] leading-7 text-text-secondary">
            {text(brief.dasman_gcc_relevance)}
          </p>
        </ExecutionSection>

        <ExecutionSection title="Evidence Map" defaultOpen>
          <EvidenceMap rows={records(brief.evidence_map)} />
        </ExecutionSection>

        <ExecutionSection title="Hypotheses" defaultOpen>
          <div className="space-y-3">
            {[
              record(brief.primary_hypothesis),
              record(brief.secondary_hypothesis),
              record(brief.intervention_or_modification_hypothesis),
            ]
              .filter((item) => text(item.hypothesis))
              .map((item, index) => (
                <div className="rounded-2xl border border-border bg-slate-50 p-4" key={index}>
                  <p className="text-xs font-semibold uppercase tracking-[0.14em] text-text-muted">
                    {text(item.label) || (index === 2 ? "Intervention / Modification Hypothesis" : "Hypothesis")}
                  </p>
                  <p className="mt-2 text-[15px] font-medium leading-7 text-text">
                    {text(item.hypothesis)}
                  </p>
                  {text(item.rationale) ? (
                    <p className="mt-2 text-sm leading-6 text-text-secondary">
                      {text(item.rationale)}
                    </p>
                  ) : null}
                </div>
              ))}
          </div>
        </ExecutionSection>

        <ExecutionSection title="Mechanistic Model" defaultOpen>
          <MechanisticChain steps={list(record(brief.mechanistic_model).steps)} />
        </ExecutionSection>

        <ExecutionSection title="Operational Study Design" defaultOpen>
          <FieldGrid value={record(brief.operational_study_design)} />
        </ExecutionSection>

        {records(brief.adaptive_sections).map((section, index) => (
          <ExecutionSection key={`${text(section.title)}-${index}`} title={text(section.title) || "Research Note"}>
            <AdaptiveSectionContent section={section} />
          </ExecutionSection>
        ))}

        {collapsedSections.map((section) =>
          <ExecutionSection key={section.title} title={section.title}>
            {section.content}
          </ExecutionSection>
        )}
      </div>

      <details className="mt-5 rounded-2xl border border-border bg-slate-50 p-4">
        <summary className="cursor-pointer text-sm font-medium text-text">
          Sources and Validation Details
        </summary>
        <div className="mt-4 space-y-4 text-sm text-text-secondary">
          <BriefDetailSection section={{ title: "Sources", items: records(output.sources_used).map(sourceDetail) }} />
          {list(output.tool_warnings).length ? (
            <BriefDetailSection section={{ title: "Tool Warnings", items: list(output.tool_warnings) }} />
          ) : null}
        </div>
      </details>
    </div>
  );
}

function ExecutionSection({
  title,
  children,
  defaultOpen = false,
}: {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  if (!defaultOpen) {
    return (
      <details className="py-5">
        <summary className="cursor-pointer text-sm font-semibold uppercase tracking-[0.14em] text-text">
          {title}
        </summary>
        <div className="mt-4">{children}</div>
      </details>
    );
  }
  return (
    <section className="py-5">
      <h3 className="text-sm font-semibold uppercase tracking-[0.14em] text-text">{title}</h3>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function AdaptiveSectionContent({ section }: { section: JsonMap }) {
  const content = section.content;
  const layout = text(section.layout);
  if (layout === "field_grid" && content && typeof content === "object" && !Array.isArray(content)) {
    return <FieldGrid value={record(content)} />;
  }
  if (Array.isArray(content)) {
    return <PlainList items={list(content)} />;
  }
  if (content && typeof content === "object") {
    return <FieldGrid value={record(content)} />;
  }
  return <p className="text-[15px] leading-7 text-text-secondary">{text(content)}</p>;
}

function EvidenceMap({ rows }: { rows: JsonMap[] }) {
  if (!rows.length) {
    return <p className="text-sm text-text-secondary">No validated evidence map was produced.</p>;
  }
  return (
    <div className="space-y-5">
      {rows.map((row, index) => (
        <article className="overflow-hidden rounded-3xl border border-border bg-white shadow-sm" key={index}>
          <div className="border-b border-border bg-slate-50 px-5 py-4">
            <div className="flex flex-wrap items-center gap-2">
              <EvidenceBadge tone={toneForStrength(text(row.evidence_strength))}>
                {text(row.evidence_strength) || "Weak"}
              </EvidenceBadge>
              <EvidenceBadge>{text(row.evidence_tier_label) || labelize(text(row.evidence_tier))}</EvidenceBadge>
              <EvidenceBadge>{text(row.species_context_label) || labelize(text(row.species_context))}</EvidenceBadge>
              <EvidenceBadge>{text(row.source_count) || records(row.supporting_sources).length} source(s)</EvidenceBadge>
            </div>
            <p className="mt-3 text-xs font-semibold uppercase tracking-[0.14em] text-text-muted">
              Claim {index + 1}
            </p>
            <p className="mt-2 text-[16px] font-semibold leading-7 text-text">{text(row.claim)}</p>
            {text(row.evidence_role) || text(row.evidence_summary) ? (
              <p className="mt-2 text-sm leading-6 text-text-secondary">
                {text(row.evidence_role) || text(row.evidence_summary)}
              </p>
            ) : null}
          </div>

          <div className="grid gap-0 md:grid-cols-[1.25fr_0.85fr]">
            <div>
              <EvidenceCell title="Linked Sources" padded>
                <SourceLabelList sources={records(row.supporting_sources)} />
              </EvidenceCell>
            </div>
            <div className="border-t border-border md:border-l md:border-t-0">
              <EvidenceCell title="What It Means" padded>
                {text(row.evidence_summary) || "Evidence support was not summarized."}
              </EvidenceCell>
            </div>
          </div>
          <div className="grid gap-0 border-t border-border md:grid-cols-3">
            <EvidenceCell title="Critic Check">
              <div className="space-y-2">
                <p>{text(row.critic_assessment) || "No critic assessment was produced."}</p>
                {text(row.support_classification) || text(row.overclaiming_risk) ? (
                  <p className="text-xs text-text-muted">
                    {[labelize(text(row.support_classification)), riskLabel(text(row.overclaiming_risk))]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                ) : null}
                {text(row.recommended_reframe) ? (
                  <p className="text-xs text-text-muted">Reframe: {text(row.recommended_reframe)}</p>
                ) : null}
              </div>
            </EvidenceCell>
            <EvidenceCell title="Gap">
              {text(row.gap) || "The gap was not specified."}
            </EvidenceCell>
            <EvidenceCell title="Study Contribution">
              {text(row.how_this_study_fills_the_gap) || "The proposed study directly tests this gap."}
            </EvidenceCell>
          </div>
        </article>
      ))}
    </div>
  );
}

function EvidenceBadge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "strong" | "moderate" | "weak" | "neutral";
}) {
  const toneClass =
    tone === "strong"
      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
      : tone === "moderate"
        ? "border-amber-200 bg-amber-50 text-amber-800"
        : tone === "weak"
          ? "border-slate-200 bg-white text-text-secondary"
          : "border-border bg-white text-text-secondary";
  return (
    <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold uppercase tracking-[0.08em] ${toneClass}`}>
      {children}
    </span>
  );
}

function EvidenceCell({ title, children, padded = false }: { title: string; children: ReactNode; padded?: boolean }) {
  return (
    <div className={padded ? "p-5" : "border-t border-border p-5 md:border-t-0"}>
      <p className="text-xs font-semibold uppercase tracking-[0.14em] text-text-muted">{title}</p>
      <div className="mt-2 text-sm leading-6 text-text-secondary">{children}</div>
    </div>
  );
}

function SourceLabelList({ sources }: { sources: JsonMap[] }) {
  if (!sources.length) {
    return (
      <p className="text-sm leading-6 text-text-secondary">
        No backend-verified source is linked to this claim yet. Treat it as a research gap or hypothesis.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {sources.map((source, index) => (
        <li className="rounded-2xl border border-border bg-slate-50 p-3" key={index}>
          <p className="font-medium leading-6 text-text">{text(source.title) || text(source.label)}</p>
          <p className="mt-1 text-xs leading-5 text-text-muted">
            {[text(source.year_or_date), text(source.journal_or_source), text(source.pmid_doi_nct)]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <EvidenceBadge>{text(source.source_type_label) || labelize(text(source.source_type))}</EvidenceBadge>
            <EvidenceBadge>{text(source.evidence_tier_label) || labelize(text(source.evidence_tier))}</EvidenceBadge>
            <EvidenceBadge>{text(source.species_context_label) || labelize(text(source.species_context))}</EvidenceBadge>
          </div>
          {text(source.what_it_supports) ? (
            <p className="mt-2 text-xs leading-5 text-text-muted">Supports: {text(source.what_it_supports)}</p>
          ) : null}
          {text(source.translation_limitation) ? (
            <p className="mt-1 text-xs leading-5 text-text-muted">
              Limitation: {text(source.translation_limitation)}
            </p>
          ) : null}
          {text(source.dataset_reuse_opportunity) ? (
            <p className="mt-1 text-xs leading-5 text-text-muted">
              Reuse opportunity: {text(source.dataset_reuse_opportunity)}
            </p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function toneForStrength(value: string): "strong" | "moderate" | "weak" | "neutral" {
  const normalized = value.toLowerCase();
  if (normalized.includes("strong") || normalized.includes("high")) return "strong";
  if (normalized.includes("moderate") || normalized.includes("medium") || normalized.includes("indirect")) {
    return "moderate";
  }
  if (normalized.includes("weak") || normalized.includes("low")) return "weak";
  return "neutral";
}

function riskLabel(value: string) {
  const normalized = value.toLowerCase();
  if (!normalized) return "";
  return `${labelize(normalized)} overclaiming risk`;
}

function MechanisticChain({ steps }: { steps: string[] }) {
  if (!steps.length) {
    return <p className="text-sm text-text-secondary">No ordered mechanism chain was produced.</p>;
  }
  return (
    <ol className="space-y-2">
      {steps.map((step, index) => (
        <li className="flex gap-3 text-[15px] leading-7 text-text-secondary" key={`${step}-${index}`}>
          <span className="mt-1 flex size-6 shrink-0 items-center justify-center rounded-full border border-border bg-slate-50 text-xs font-medium text-text">
            {index + 1}
          </span>
          <span>{step}</span>
        </li>
      ))}
    </ol>
  );
}

function FieldGrid({ value }: { value: JsonMap }) {
  const fields = Object.entries(value).filter(([, fieldValue]) => text(fieldValue) || list(fieldValue).length);
  if (!fields.length) {
    return <p className="text-sm text-text-secondary">No structured details were produced.</p>;
  }
  return (
    <dl className="grid gap-3 md:grid-cols-2">
      {fields.map(([key, fieldValue]) => (
        <div className="rounded-2xl border border-border bg-slate-50 p-4" key={key}>
          <dt className="text-xs font-semibold uppercase tracking-[0.14em] text-text-muted">
            {labelize(key)}
          </dt>
          <dd className="mt-2 text-sm leading-6 text-text-secondary">
            {list(fieldValue).length ? list(fieldValue).join(", ") : text(fieldValue)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function PlainList({ items }: { items: string[] }) {
  if (!items.length) return <p className="text-sm text-text-secondary">None specified.</p>;
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li className="text-[15px] leading-7 text-text-secondary" key={`${item}-${index}`}>
          {item}
        </li>
      ))}
    </ul>
  );
}

function shortTitle(value: string) {
  return value.length > 180 ? `${value.slice(0, 180).trim()}...` : value;
}

function BriefSectionView({ section }: { section: BriefSection }) {
  const hasManyItems = (section.items?.length ?? 0) > 3;
  const shouldCollapse = hasManyItems && !section.defaultOpen;
  const content = (
    <div className="space-y-3">
      {section.body ? <p className="text-[15px] leading-7 text-text-secondary">{section.body}</p> : null}
      {section.items?.length ? <BriefItems items={section.items} /> : null}
    </div>
  );

  if (shouldCollapse) {
    return (
      <details className="py-5">
        <summary className="cursor-pointer text-sm font-semibold uppercase tracking-[0.14em] text-text">
          {section.title}
        </summary>
        <div className="mt-4">{content}</div>
      </details>
    );
  }

  return (
    <section className="py-5">
      <h3 className="text-sm font-semibold uppercase tracking-[0.14em] text-text">
        {section.title}
      </h3>
      <div className="mt-4">{content}</div>
    </section>
  );
}

function BriefItems({ items }: { items: Array<string | JsonMap> }) {
  return (
    <div className="space-y-3">
      {items.map((item, index) => (
        <div className="rounded-2xl border border-border bg-slate-50 p-4" key={index}>
          {typeof item === "string" ? (
            <p className="text-[15px] leading-7 text-text-secondary">{item}</p>
          ) : (
            <StructuredItem item={item} />
          )}
        </div>
      ))}
    </div>
  );
}

function StructuredItem({ item }: { item: JsonMap }) {
  const title =
    text(item.short_title) ||
    text(item.research_direction) ||
    text(item.hypothesis_or_direction) ||
    text(item.modified_idea) ||
    text(item.gap) ||
    text(item.finding) ||
    text(item.test) ||
    text(item.recommendation) ||
    text(item.title);
  const fields = Object.entries(item).filter(
    ([key, value]) =>
      !hiddenKey(key) &&
      Boolean(text(value) || list(value).length),
  );

  return (
    <div>
      {title ? <p className="font-medium leading-6 text-text">{title}</p> : null}
      <dl className={title ? "mt-3 space-y-2" : "space-y-2"}>
        {fields.map(([key, value]) => (
          <div key={key}>
            <dt className="text-xs font-medium uppercase tracking-[0.12em] text-text-muted">
              {labelize(key)}
            </dt>
            <dd className="mt-1 text-[15px] leading-7 text-text-secondary">
              {list(value).length ? list(value).join(", ") : text(value)}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function BriefDetailSection({ section }: { section: BriefSection }) {
  return (
    <section>
      <h4 className="text-xs font-semibold uppercase tracking-[0.14em] text-text">
        {section.title}
      </h4>
      {section.body ? <p className="mt-2 leading-6">{section.body}</p> : null}
      {section.items?.length ? (
        <ul className="mt-2 space-y-2">
          {section.items.map((item, index) => (
            <li key={index} className="leading-6">
              {typeof item === "string" ? item : compactItem(item)}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function briefForRun(mode: string, output: JsonMap) {
  if (mode === "discovery") return discoveryBrief(output);
  if (mode === "novelty") return noveltyBrief(output);
  if (mode === "experiment") return experimentBrief(output);
  if (mode === "report") return reportBrief(output);
  return null;
}

function discoveryBrief(output: JsonMap) {
  const program = record(output.research_program);
  const hypotheses = records(output.generated_hypotheses);
  const ledger = records(output.evidence_ledger);
  const mechanisms = records(output.mechanism_map);
  const animalEvidence = records(output.sources_used).filter((source) =>
    ["animal_model_evidence", "in_vitro_cell_evidence", "mechanism_evidence"].includes(
      text(source.evidence_tier),
    ),
  );
  const imagingSources = records(output.sources_used).filter(
    (source) => text(source.evidence_tier) === "imaging_dataset_evidence",
  );

  return cleanBrief({
    title: text(program.strongest_research_direction) || "Discovery Lab Brief",
    subtitle: text(output.research_goal_interpretation),
    sections: [
      {
        title: "Core Direction",
        body: text(program.strongest_research_direction) || text(output.research_goal_interpretation),
        defaultOpen: true,
      },
      {
        title: "Why It Matters",
        body: text(program.why_this_direction_wins) || firstText(hypotheses, "why_it_matters"),
        defaultOpen: true,
      },
      {
        title: "Evidence Signals",
        items: ledger.map((item) => ({
          finding: item.finding,
          evidence_tier: item.evidence_tier,
          species_context: item.species_context,
          confidence: item.confidence,
          what_it_does_not_prove: item.what_it_does_not_prove,
        })),
      },
      {
        title: "Mechanistic Rationale",
        items: mechanisms.map((item) => ({
          mechanism: item.mechanism,
          pathway_or_process: item.pathway_or_process,
          relevant_targets_or_genes: item.relevant_targets_or_genes,
          biomarker_implication: item.biomarker_implication,
          translation_limitation: item.translation_limitation,
        })),
      },
      {
        title: "Animal / Translational Evidence",
        items: animalEvidence.length
          ? animalEvidence.map(sourceCard)
          : [
              "No dedicated animal model or in vitro/cell evidence was returned for this run. Animal-to-human translation remains a validation gap, not established clinical proof.",
            ],
      },
      {
        title: "Imaging Dataset Opportunities",
        items: imagingSources.length
          ? imagingSources.map(sourceCard)
          : [
              "No dedicated imaging dataset source was returned for this run. Public retinal/OCT or biological imaging reuse should be checked before claiming dataset feasibility or local GCC validity.",
            ],
      },
      {
        title: "Hypothesis Candidates",
        items: hypotheses.map((hypothesis) => ({
          short_title: hypothesis.short_title,
          hypothesis: hypothesis.hypothesis,
          hypothesis_type: hypothesis.hypothesis_type,
          possible_mechanism: hypothesis.possible_mechanism,
          novelty_angle: hypothesis.novelty_angle,
          validation_needed: hypothesis.validation_needed,
        })),
      },
      {
        title: "Translational Gaps",
        items: [
          ...records(output.negative_space_gaps).map((gap) => ({
            gap: gap.gap,
            research_opportunity: gap.research_opportunity,
            data_or_search_needed: gap.data_or_search_needed,
          })),
          ...records(output.unsupported_or_missing_evidence).map((gap) => ({
            gap: gap.gap,
            why_it_matters: gap.why_it_matters,
            suggested_search_or_data_needed: gap.suggested_search_or_data_needed,
          })),
        ],
      },
      {
        title: "Validation Path",
        items: records(output.validation_ladder).map((item) => ({
          stage: item.stage,
          test: item.test,
          success_criterion: item.success_criterion,
          failure_signal: item.failure_signal,
        })),
      },
      {
        title: "Suggested Study Path",
        body: text(program.recommended_first_study),
        items: [
          text(program.minimum_dataset_needed)
            ? { title: "Minimum Dataset", summary: program.minimum_dataset_needed }
            : {},
          text(program.possible_publication_angle)
            ? { title: "Publication Angle", summary: program.possible_publication_angle }
            : {},
        ],
      },
      { title: "Next Steps", items: list(output.suggested_next_steps).concat(list(program.next_3_steps)) },
    ],
    details: [
      { title: "Sources", items: records(output.sources_used).map(sourceDetail) },
      { title: "Tool Warnings", items: list(output.tool_warnings) },
      { title: "Limitations", items: list(output.overall_limitations) },
    ],
  });
}

function noveltyBrief(output: JsonMap) {
  const recommendation = record(output.final_recommendation);
  return cleanBrief({
    title: "Novelty Radar Brief",
    subtitle: text(output.idea_interpretation),
    sections: [
      {
        title: "Core Direction",
        body: text(output.idea_interpretation),
        defaultOpen: true,
      },
      {
        title: "Why It Matters",
        body: text(output.novelty_reason) || text(recommendation.reason),
        defaultOpen: true,
      },
      {
        title: "Evidence Signals",
        items: records(output.similar_existing_work).map((item) => ({
          summary: item.summary,
          similarity_type: item.similarity_type,
        })),
      },
      {
        title: "Translational Gaps",
        items: [
          ...records(output.underexplored_gaps).map((gap) => ({
            gap: gap.gap,
            why_it_matters: gap.why_it_matters,
          })),
          {
            title: "GCC / Kuwait Gap",
            summary: text(record(output.gcc_kuwait_gap).explanation),
            status: record(output.gcc_kuwait_gap).status,
          },
        ],
      },
      {
        title: "Validation Path",
        items: records(output.suggested_novel_angles).map((angle) => ({
          modified_idea: angle.modified_idea,
          why_more_novel: angle.why_more_novel,
          validation_needed: angle.validation_needed,
        })),
      },
      {
        title: "Suggested Study Path",
        body: text(recommendation.reason),
        items: [{ recommendation: recommendation.recommendation }],
      },
    ],
    details: [
      { title: "Sources", items: records(output.sources_used).map(sourceDetail) },
      { title: "Tool Warnings", items: list(output.tool_warnings) },
    ],
  });
}

function experimentBrief(output: JsonMap) {
  return cleanBrief({
    title: text(output.study_title) || "Experiment Designer Brief",
    subtitle: text(output.research_question),
    sections: [
      { title: "Core Direction", body: text(output.hypothesis), defaultOpen: true },
      { title: "Why It Matters", body: text(output.background_rationale), defaultOpen: true },
      {
        title: "Evidence Signals",
        items: records(output.evidence_backed_design_notes).map((item) => ({ note: item.note })),
      },
      {
        title: "Hypothesis Candidates",
        items: [{ hypothesis: output.hypothesis, study_design_type: output.study_design_type }],
      },
      {
        title: "Validation Path",
        items: [
          { title: "Primary Outcome", summary: output.primary_outcome },
          { title: "Analysis Plan", summary: output.statistical_analysis_plan },
          { title: "Data Collection", summary: output.data_collection_plan },
        ],
      },
      {
        title: "Suggested Study Path",
        items: [
          { title: "Population", summary: output.target_population },
          { title: "Exposure / Intervention", summary: output.exposure_or_intervention },
          { title: "Comparator", summary: output.comparator_or_control },
          { title: "Expected Contribution", summary: output.expected_contribution },
        ],
      },
      { title: "Translational Gaps", items: list(output.limitations).concat(list(output.feasibility_risks)) },
      { title: "Next Steps", items: list(output.next_steps) },
    ],
    details: [
      { title: "Variables", items: records(output.variables_to_collect) },
      { title: "Confounders", items: records(output.confounders_to_control) },
      { title: "Sources", items: records(output.sources_used).map(sourceDetail) },
      { title: "Tool Warnings", items: list(output.tool_warnings) },
    ],
  });
}

function reportBrief(output: JsonMap) {
  return cleanBrief({
    title: text(output.report_title) || "Report Builder Brief",
    subtitle: text(output.objective),
    sections: [
      { title: "Core Direction", body: text(output.objective), defaultOpen: true },
      { title: "Why It Matters", body: text(output.executive_summary), defaultOpen: true },
      { title: "Evidence Signals", body: text(output.evidence_summary) },
      { title: "Hypothesis Candidates", body: text(output.hypothesis_or_research_question) },
      { title: "Translational Gaps", body: text(output.research_gap), items: list(output.limitations) },
      { title: "Validation Path", body: text(output.methods_or_study_design) },
      { title: "Suggested Study Path", body: text(output.expected_contribution) },
      { title: "Next Steps", items: list(output.next_steps) },
    ],
    details: [
      { title: "References / Sources", items: records(output.references_or_sources_used).map(sourceDetail) },
      { title: "Ethics / Privacy", items: list(output.ethical_or_privacy_notes) },
      { title: "Tool Warnings", items: list(output.tool_warnings) },
      { title: "Overall Limitations", items: list(output.overall_limitations) },
    ],
  });
}

function finalOutput(run: AgentRun): JsonMap | null {
  const step = [...run.steps]
    .reverse()
    .find((item) => item.agent_name === "final_response" && item.output_json);
  return step?.output_json ?? null;
}

function sourceCard(source: JsonMap): JsonMap {
  return {
    title: source.title,
    source_type: source.source_type,
    evidence_tier: source.evidence_tier,
    species_context: source.species_context,
    imaging_source_type: source.imaging_source_type,
    dataset_reuse_opportunity: source.dataset_reuse_opportunity,
    translation_limitation: source.translation_limitation,
  };
}

function sourceDetail(source: JsonMap): JsonMap {
  return {
    title: source.title,
    source_type: source.source_type,
    evidence_tier: source.evidence_tier,
    species_context: source.species_context,
    imaging_source_type: source.imaging_source_type,
    access_notes: source.access_notes,
    license_notes: source.license_notes,
    translation_limitation: source.translation_limitation,
  };
}

function cleanBrief(brief: {
  title: string;
  subtitle?: string;
  sections: BriefSection[];
  details: BriefSection[];
}) {
  return {
    ...brief,
    sections: brief.sections.filter(hasSectionContent),
    details: brief.details.filter(hasSectionContent),
  };
}

function hasSectionContent(section: BriefSection) {
  return Boolean(section.body || section.items?.some((item) => compactItem(item)));
}

function compactItem(item: string | JsonMap): string {
  if (typeof item === "string") return text(item);
  return Object.entries(item)
    .filter(([key, value]) => !hiddenKey(key) && Boolean(text(value) || list(value).length))
    .map(([key, value]) => `${labelize(key)}: ${list(value).length ? list(value).join(", ") : text(value)}`)
    .join("; ");
}

function firstText(items: JsonMap[], key: string) {
  return text(items.find((item) => text(item[key]))?.[key]);
}

function record(value: unknown): JsonMap {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as JsonMap) : {};
}

function records(value: unknown): JsonMap[] {
  return Array.isArray(value) ? value.map(record).filter((item) => Object.keys(item).length) : [];
}

function list(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(text).filter(Boolean);
  const valueText = text(value);
  return valueText ? [valueText] : [];
}

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return redactSourceIds(value.trim());
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

function redactSourceIds(value: string) {
  return value.replace(
    /\b(?:pubmed|semantic_scholar|open_targets|clinical_trials|monarch|mgi|imaging_dataset_registry|bioimage_archive|idr):[A-Za-z0-9_.:-]+/gi,
    "validated source",
  );
}

function hiddenKey(key: string) {
  return (
    key === "source_ids" ||
    key === "supporting_source_ids" ||
    key === "ai_reasoning_ids" ||
    key === "matching_trial_source_ids" ||
    key === "open_targets_source_ids" ||
    key === "external_id" ||
    key === "source_id" ||
    key === "url" ||
    key === "doi" ||
    key === "id" ||
    key === "title"
  );
}

function labelize(value: string) {
  return value
    .replaceAll("_", " ")
    .replaceAll("/", " / ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}
