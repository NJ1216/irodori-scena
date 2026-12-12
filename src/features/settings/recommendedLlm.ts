import { useEffect, useState } from "react";
import { api } from "../../api";
import type { RecommendedLlm } from "../../api-llm";

/** Authority: decisions/Recommended built-in LLM model.md (owner-approved wording). */
export type RecommendationState = { status: "loading" } | { status: "error" } | { status: "ready"; value: RecommendedLlm };

/** Decimal gigabytes, rounded to a whole number, as in the approved mock ("約15GB"). */
export const approximateSize = (bytes: number) => `約${Math.max(1, Math.round(bytes / 1_000_000_000))}GB`;

export function useRecommendedLlm(): RecommendationState {
  const [state, setState] = useState<RecommendationState>({ status: "loading" });
  useEffect(() => {
    let alive = true;
    api
      .recommendedLlmModel()
      .then((value) => alive && setState({ status: "ready", value }))
      .catch(() => alive && setState({ status: "error" }));
    return () => {
      alive = false;
    };
  }, []);
  return state;
}
