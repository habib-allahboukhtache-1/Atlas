import type { StageTiming } from "@/lib/api";

/**
 * The measured pipeline stages of a semantic-mode response (Phase 7):
 * real per-stage wall-clock numbers from the API, labelled by what
 * the stage did. Renders nothing for lexical methods (no stages).
 */

const STAGE_LABELS: Record<string, string> = {
  lexical: "retrieving (BM25)",
  semantic: "embedding + vector",
  fusion: "fusing",
  rerank: "reranking",
};

export function StageStrip({ stages }: { stages: StageTiming[] }) {
  if (stages.length === 0) return null;
  return (
    <p
      className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-[11px] text-ink-faint"
      aria-label="Measured pipeline stages"
    >
      {stages.map((stage) => (
        <span key={stage.name}>
          {STAGE_LABELS[stage.name] ?? stage.name}{" "}
          <span className="text-ink-muted">{stage.ms.toFixed(1)} ms</span>
        </span>
      ))}
    </p>
  );
}