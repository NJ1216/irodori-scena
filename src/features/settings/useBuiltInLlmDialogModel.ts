/* eslint-disable react-hooks/set-state-in-effect, react-hooks/refs -- The model preserves the dialog's request-generation guard and controlled selection reset. */
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api } from "../../api";
import { chooseDirectory } from "../../api-runtime";
import { isWindows } from "../shared/platform";
import { ApiError } from "../../api-error";
import { retryableStatusFailure } from "../shared/pollingErrors";
import { useSequentialPolling } from "../shared/useSequentialPolling";
import { availableHfTagValues, type HfFilterKind, type HfModel, searchOrderOptions, type HfSearchOrder } from "./huggingFaceModelUi";
import { modelMatches, needsModelMetadata, mergeModelMetadata } from "./hfGgufCatalog";
import { additionError, additionFinished, additionState } from "./modelAddition";
import { useHfGgufSelection } from "./useHfGgufSelection";
import { errorMessage } from "../../api-failure";
import type { RecommendedLlmModel } from "../../api-llm";
import { useRecommendedLlm } from "./recommendedLlm";

export type Download = Awaited<ReturnType<typeof api.huggingFaceDownload>>;
export type LocalModel = Awaited<ReturnType<typeof api.scanExternalLlmModels>>["models"][number];
const POLL_MS = 700;

/** The server no longer knows the download job, so nothing is left to cancel. */
const jobGone = (error: unknown) => error instanceof ApiError && (error.status === 404 || error.status === 410);

function useHfSearch(blocked: React.RefObject<boolean>) {
  const [query, setQuery] = useState("");
  const [models, setModels] = useState<HfModel[]>([]);
  const [selected, setSelected] = useState("");
  const [maxSizeGb, setMaxSizeGb] = useState<number | null>(null);
  const [order, setOrder] = useState<HfSearchOrder>("downloads");
  const [tags, setTags] = useState<Set<string>>(new Set());
  const [searching, setSearching] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [message, setMessage] = useState("");
  const generation = useRef(0);
  const timer = useRef<number | null>(null);
  const visible = models.filter((model) => modelMatches(model, maxSizeGb ?? 0, tags));
  const tagGroups = useMemo(() => (["publisher", "family", "parameters", "quantization", "purpose", "role", "compatibility"] as const).map((kind) => ({ kind, values: availableHfTagValues(models, tags, kind) })), [models, tags]);
  useEffect(
    () => () => {
      if (timer.current != null) window.clearTimeout(timer.current);
    },
    [],
  );
  async function search(event?: FormEvent, filters = tags, reset = false, requestedOrder = order) {
    event?.preventDefault();
    if (event && blocked.current) return;
    if (timer.current != null) window.clearTimeout(timer.current);
    const nextOrder = searchOrderOptions(requestedOrder, Boolean(event));
    setOrder(nextOrder.selected);
    const current = ++generation.current;
    if (reset) setTags(new Set());
    setSearching(true);
    setCompleted(false);
    setMessage("対応モデルを探しています…");
    try {
      const result = await api.searchHuggingFace(query, [...filters], nextOrder.request);
      if (current !== generation.current) return;
      setModels(result.models);
      setMessage("");
      setCompleted(true);
      setSearching(false);
      const missing = result.models.filter(needsModelMetadata).map(({ repoId, revision }) => ({ repoId, revision }));
      if (missing.length) {
        const metadata = await api.huggingFaceMetadata(missing);
        if (current === generation.current) setModels((value) => mergeModelMetadata(value, metadata.models));
      }
    } catch (error) {
      if (current === generation.current) {
        setCompleted(false);
        setMessage(`検索できませんでした: ${errorMessage(error)}`);
      }
    } finally {
      if (current === generation.current) setSearching(false);
    }
  }
  const queue = (next: Set<string>, nextOrder = order) => {
    setTags(next);
    if (timer.current != null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void search(undefined, next, false, nextOrder), 400);
  };
  const toggleTag = (tag: { kind: HfFilterKind; value: string }) => {
    const next = new Set(tags);
    const key = `${tag.kind}:${tag.value}`;
    if (next.has(key)) next.delete(key);
    else next.add(key);
    queue(next);
  };
  return { query, setQuery, models, selected, setSelected, maxSizeGb, setMaxSizeGb, order, setOrder, tags, visible, tagGroups, searching, completed, message, setMessage, search, queue, toggleTag };
}

function useHfDownload(search: ReturnType<typeof useHfSearch>, route: string, onAdded: (name: string, cardId?: string) => Promise<void>) {
  const [starting, setStarting] = useState(false);
  const [status, setStatus] = useState<Download | null>(null);
  const [speed, setSpeed] = useState(0);
  const [token, setToken] = useState("");
  const [hasToken, setHasToken] = useState(false);
  const [needsToken, setNeedsToken] = useState(false);
  const [tracked, setTracked] = useState<{ jobId: string; displayName: string } | null>(null);
  const pollFailed = useRef(false);
  const samples = useRef<number[]>([]);
  const previous = useRef<{ bytes: number; at: number } | null>(null);
  const selection = useHfGgufSelection(search.selected, route === "hf", search.maxSizeGb ?? 0, search.tags);
  useEffect(() => {
    if (route === "hf")
      void api
        .huggingFaceTokenStatus()
        .then((value) => setHasToken(value.hasToken))
        .catch(() => setHasToken(false));
  }, [route]);
  useEffect(() => {
    if (search.selected && route === "hf" && !search.visible.some((model) => model.repoId === search.selected)) {
      search.setSelected("");
      setNeedsToken(false);
    }
  }, [route, search]);
  const stopTracking = () => {
    setTracked(null);
    setSpeed(0);
    samples.current = [];
    previous.current = null;
  };
  const measureSpeed = (next: Download) => {
    const now = performance.now();
    const prior = previous.current;
    if (prior) {
      const sample = Math.max(0, next.downloadedBytes - prior.bytes) / Math.max(0.001, (now - prior.at) / 1000);
      samples.current = [...samples.current.slice(-3), sample];
      setSpeed(samples.current.reduce((sum, value) => sum + value, 0) / samples.current.length);
    }
    previous.current = { bytes: next.downloadedBytes, at: now };
  };
  useSequentialPolling({
    enabled: tracked != null,
    intervalMs: POLL_MS,
    initialDelayMs: POLL_MS,
    poll: () => api.huggingFaceDownload(tracked!.jobId),
    terminal: additionFinished,
    onResult: async (next) => {
      if (pollFailed.current) search.setMessage("");
      pollFailed.current = false;
      measureSpeed(next);
      setStatus(next);
      if (!additionFinished(next)) return;
      stopTracking();
      if (additionState(next) !== "complete") return search.setMessage(additionError(next));
      try {
        await onAdded(tracked!.displayName, next.cardId);
      } catch (error) {
        search.setMessage(errorMessage(error));
      }
    },
    errorPolicy: (reason) => (retryableStatusFailure(reason) ? "retry" : "stop"),
    onError: (reason) => {
      pollFailed.current = true;
      search.setMessage((reason as Error).message);
      if (retryableStatusFailure(reason)) return;
      // Keep the last status unless the job is gone: the server job may still run, so Cancel must stay available.
      if (jobGone(reason)) setStatus(null);
      stopTracking();
    },
  });
  async function download() {
    const model = search.models.find((item) => item.repoId === search.selected);
    if (!model || starting || (isWindows() && !selection.selectedVariant)) return;
    if (model.gated && !hasToken && !token.trim()) {
      setNeedsToken(true);
      return;
    }
    await start(model.repoId, selection.selectedVariant || undefined, model.displayName, async () => {
      if (!model.gated || !token.trim()) return;
      await api.saveHuggingFaceToken(token);
      setToken("");
      setHasToken(true);
    });
  }
  /** Searched and pinned recommended models share one managed download and its tracking. */
  async function start(repoId: string, variant: string | undefined, displayName: string, before?: () => Promise<void>) {
    setStarting(true);
    try {
      await before?.();
      const job = await api.downloadHuggingFace(repoId, variant);
      const next = await api.huggingFaceDownload(job.id);
      setStatus(next);
      previous.current = { bytes: next.downloadedBytes, at: performance.now() };
      setTracked({ jobId: job.id, displayName });
    } catch (error) {
      search.setMessage(errorMessage(error));
    } finally {
      setStarting(false);
    }
  }
  async function cancel() {
    if (!status) return;
    const before = status;
    setStatus({ ...status, state: "cancelling" });
    try {
      setStatus((await api.cancelHuggingFaceDownload(status.id)) as Download);
    } catch (error) {
      setStatus(jobGone(error) ? null : before);
      search.setMessage(`取消を要求できませんでした: ${errorMessage(error)}`);
    }
  }
  return { ...selection, starting, status, speed, token, setToken, needsToken, setNeedsToken, download, start, cancel };
}

function useLocalModels(onAdded: (name: string, cardId?: string) => Promise<void>, setMessage: (value: string) => void) {
  const [models, setModels] = useState<LocalModel[]>([]);
  const [selected, setSelected] = useState("");
  const [registering, setRegistering] = useState(false);
  async function choose() {
    try {
      const path = await chooseDirectory("LLMモデルを含むフォルダを選択してください");
      if (!path) return;
      const result = await api.scanExternalLlmModels(path);
      setModels(result.models);
      setMessage(result.models.length ? "利用できるモデルを選んでください。" : "利用できるモデルが見つかりませんでした。");
    } catch (error) {
      setMessage(`フォルダを確認できませんでした: ${errorMessage(error)}`);
    }
  }
  async function register() {
    const model = models.find((item) => item.id === selected);
    if (!model) return;
    setRegistering(true);
    try {
      const result = await api.registerExternalLlmModel(model.path);
      await onAdded(model.displayName, result.card.id);
    } catch (error) {
      setMessage(`登録できませんでした: ${errorMessage(error)}`);
    } finally {
      setRegistering(false);
    }
  }
  return { models, selected, setSelected, registering, choose, register };
}

export function useBuiltInLlmDialogModel(onAdded: (name: string, cardId?: string) => Promise<void>) {
  const [route, setRoute] = useState<"start" | "hf" | "local">("start");
  const blocked = useRef(false);
  const search = useHfSearch(blocked);
  const download = useHfDownload(search, route, onAdded);
  const local = useLocalModels(onAdded, search.setMessage);
  const recommendation = useRecommendedLlm();
  const busy = search.searching || download.starting || local.registering || (!!download.status && !additionFinished(download.status));
  blocked.current = busy;
  const downloadRecommended = (model: RecommendedLlmModel) => {
    if (busy) return;
    search.setMessage("");
    void download.start(model.repoId, model.variant ?? undefined, model.displayName);
  };
  return { route, setRoute, search, download, local, recommendation, downloadRecommended, busy };
}
