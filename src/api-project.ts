import type { LoraMix, LoraReference } from "./types/project";
import type {
  CastImportPreparation,
  Character,
  CharacterProfile,
  DialogueLine,
  DraftJob,
  ExportJob,
  ImagePromptPreferences,
  ImagePromptSuggestionRequest,
  LineGenerationResult,
  LlmSessionUsage,
  ProfileSuggestionJob,
  ProfileSuggestionRequest,
  ProfileSuggestionResult,
  ProgressEvent,
  ProjectBackupResult,
  ProjectOptimizationResult,
  RhubarbInstallJob,
  RhubarbStatus,
  StudioProject,
  VoiceCandidate,
  VoiceDesignEmotion,
  WorkspaceResult,
} from "./types";
import type { CandidateGenerationOptions, VoiceDesign } from "./features/characters/voiceDesign";
import type { ScriptAssistantJob } from "./features/script/scriptAssistantTypes";
import { streamApiEvents } from "./api-runtime";
import { readFileAsBase64, request, sendJson } from "./api-core";
import { sendCancellableLlm } from "./api-inline-llm";
type ScriptAssistantApplyPayload = {
  source_signature: string;
  accepted_row_ids: string[];
  accepted_group_ids: string[];
};
export const projectApi = {
  exportCasts: (castIds: string[], destinationDir: string, overwrite = false) =>
    sendJson<{ destinationDir: string; warnings?: string[]; results: Array<{ castId: string; name?: string; status: "exported" | "failed"; path?: string; error?: string }> }>("POST", "/api/casts/export", { cast_ids: castIds, destination_dir: destinationDir, overwrite }),
  prepareCastImport: (paths: string[]) => sendJson<CastImportPreparation>("POST", "/api/casts/import/prepare", { paths }),
  commitCastImport: (sessionId: string, decisions: Array<{ incomingKey: string; action: "overwrite" | "skip" }>) =>
    sendJson<{ applied: Array<{ key: string; castId: string; status: string }>; skipped: Array<{ key: string; status: string }>; project: StudioProject }>("POST", "/api/casts/import/commit", { session_id: sessionId, decisions: decisions.map((item) => ({ incoming_key: item.incomingKey, action: item.action })) }),
  cancelCastImport: (sessionId: string) => sendJson<{ cancelled: boolean }>("POST", "/api/casts/import/cancel", { session_id: sessionId }),
  chooseEngineDirectory: (directory?: string) =>
    request<{ engineDir: string }>("/api/settings/engine-directory", {
      method: "POST",
      body: directory ? JSON.stringify({ path: directory }) : undefined,
    }),
  saveProject: (project: StudioProject) => sendJson<StudioProject>("PUT", "/api/project", { project, baseRevision: project.revision }),
  patchProjectMetadata: (baseRevision: number, changes: Partial<Pick<StudioProject, "title">>) => sendJson<{ revision: number }>("PATCH", "/api/project/metadata", { baseRevision, changes }),
  patchProjectSettings: (baseRevision: number, changes: Partial<StudioProject["settings"]>) => sendJson<{ revision: number }>("PATCH", "/api/project/settings", { baseRevision, changes }),
  patchProjectLine: (lineId: string, baseRevision: number, changes: Partial<DialogueLine>) => sendJson<{ revision: number }>("PATCH", `/api/lines/${encodeURIComponent(lineId)}`, { baseRevision, changes }),
  reorderCharacters: (baseRevision: number, characterIds: string[]) => sendJson<StudioProject>("PATCH", "/api/characters/order", { baseRevision, characterIds }),
  backupWorkspace: (path: string) => sendJson<ProjectBackupResult>("POST", "/api/project/backup", { path }),
  optimizeWorkspace: () => request<ProjectOptimizationResult>("/api/project/optimize", { method: "POST" }),
  optimizationStatus: () => request<{ available: boolean }>("/api/project/optimization-status"),
  importScript: (lines: Array<{ character_id: string; text: string }>) => sendJson<StudioProject>("POST", "/api/project/import-script", { lines }),
  saveWorkspace: (directory?: string) =>
    request<WorkspaceResult>("/api/project/save-workspace", {
      method: "POST",
      body: directory ? JSON.stringify({ path: directory }) : undefined,
    }),
  workspace: () => request<WorkspaceResult["workspace"]>("/api/project/workspace"),
  openWorkspace: (directory?: string) =>
    request<WorkspaceResult>("/api/project/open-workspace", {
      method: "POST",
      body: directory ? JSON.stringify({ path: directory }) : undefined,
    }),
  applyGlobalCastUpdates: (characterIds: string[]) => sendJson<StudioProject>("POST", "/api/project/apply-global-cast-updates", { character_ids: characterIds }),
  candidates: (keywords: string, count: number, sampleText: string, options?: CandidateGenerationOptions) =>
    sendJson<{ candidates: VoiceCandidate[] }>("POST", "/api/characters/candidates", {
      keywords,
      count,
      sample_text: sampleText,
      kind: options?.kind ?? "baseline",
      emotion: options?.emotion,
      reference_candidate_id: options?.referenceCandidateId,
      speech_rate: options?.speechRate,
      text_cfg: options?.textCfg,
      voice_cfg: options?.voiceCfg,
      caption_cfg: options?.captionCfg,
      style_cfg: options?.styleCfg,
      tag_cfg: options?.tagCfg,
      emotion_voice_cfg: options?.emotionVoiceCfg,
      voice_design: options?.voiceDesign,
    }),
  clearCandidates: () =>
    request<StudioProject>("/api/characters/candidates/clear", {
      method: "POST",
    }),
  clearCandidateScope: (kind: "baseline" | "emotion", options?: { emotion?: VoiceDesignEmotion; referenceCandidateId?: string }) =>
    request<StudioProject>(`/api/characters/candidates/clear-scope?${new URLSearchParams({ kind, ...(options?.emotion ? { emotion: options.emotion } : {}), ...(options?.referenceCandidateId ? { reference_candidate_id: options.referenceCandidateId } : {}) })}`, { method: "POST" }),
  importVoiceDesignReference: async (file: File, options?: { kind: "baseline" | "emotion"; emotion?: VoiceDesignEmotion; referenceCandidateId?: string }) =>
    sendJson<{ candidate: VoiceCandidate }>("POST", "/api/characters/candidates/import-reference", {
      audio_base64: await readFileAsBase64(file),
      kind: options?.kind ?? "baseline",
      emotion: options?.emotion,
      reference_candidate_id: options?.referenceCandidateId,
    }),
  acceptCandidate: (candidateId: string, name: string, profile: string) => sendJson<Character>("POST", "/api/characters/accept", { candidate_id: candidateId, name, profile }),
  importReference: async (file: File, name: string, profile: string) =>
    sendJson<Character>("POST", "/api/characters/import", {
      name,
      profile,
      audio_base64: await readFileAsBase64(file),
    }),
  updateReference: async (characterId: string, file: File) => sendJson<{ character: Character; project: StudioProject; invalidatedLines: number }>("PUT", `/api/characters/${characterId}/reference`, { audio_base64: await readFileAsBase64(file) }),
  applyCandidateReference: (characterId: string, candidateId: string) => sendJson<{ character: Character; project: StudioProject; invalidatedLines: number }>("POST", `/api/characters/${characterId}/reference/candidate`, { candidate_id: candidateId }),
  saveVoiceDesign: (payload: { baselineCandidateId: string; emotionCandidateIds: Partial<Record<VoiceDesignEmotion, string>>; name: string; profile: string; voiceKeywords: string; voiceDesign: VoiceDesign; characterId?: string }) =>
    sendJson<{ character: Character; project: StudioProject; invalidatedLines: number }>("POST", "/api/characters/voice-design/save", {
      baseline_candidate_id: payload.baselineCandidateId,
      emotion_candidate_ids: payload.emotionCandidateIds,
      name: payload.name,
      profile: payload.profile,
      voice_keywords: payload.voiceKeywords,
      voice_design: payload.voiceDesign,
      character_id: payload.characterId,
    }),
  updateCharacter: (characterId: string, name: string, profile: string, voiceKeywords: string, profileDetails: CharacterProfile, imagePrompt: string | undefined, imagePromptPreferences: ImagePromptPreferences | undefined, lora?: LoraReference | null, loraMix?: LoraMix | null) =>
    sendJson<Character>("PATCH", `/api/characters/${characterId}`, {
      name,
      profile,
      voice_keywords: voiceKeywords,
      profile_details: profileDetails,
      image_prompt: imagePrompt,
      image_prompt_preferences: imagePromptPreferences,
      ...(lora !== undefined ? { lora } : {}),
      ...(loraMix !== undefined ? { loraMix } : {}),
    }),
  updateCharacterAvatar: (characterId: string, originalImageBase64: string, thumbnailImageBase64: string) =>
    sendJson<Character>("PUT", `/api/characters/${characterId}/avatar`, {
      original_image_base64: originalImageBase64,
      thumbnail_image_base64: thumbnailImageBase64,
    }),
  deleteCharacterAvatar: (characterId: string) =>
    request<Character>(`/api/characters/${characterId}/avatar`, {
      method: "DELETE",
    }),
  deleteCharacter: (characterId: string) =>
    request<StudioProject>(`/api/characters/${characterId}`, {
      method: "DELETE",
    }),
  suggestTheme: (
    payload: {
      theme: string;
      target_minutes: number;
      character_ids: string[];
      cast_settings: Record<
        string,
        {
          emoji_expressions: boolean;
          tag_expressions?: boolean;
          sound_tags?: boolean;
          scope_tags?: boolean;
          filler_richness: boolean;
          appearance_priority: "main" | "supporting" | "standard";
        }
      >;
    },
    signal?: AbortSignal,
  ) => sendCancellableLlm<{ theme: string }>("/api/drafts/theme-suggestion", payload, signal),
  suggestVoiceDesign: (payload: { keywords: string; character_context?: string; current_selects?: { age?: string; gender?: string; pitch?: string; qualities?: string[]; style?: string } }, signal?: AbortSignal) =>
    sendCancellableLlm<{
      voiceDesign?: Partial<VoiceDesign> | null;
      baselineText?: string | null;
      emotionTexts: Partial<Record<VoiceDesignEmotion, string>>;
    }>("/api/characters/voice-design-suggestion", payload, signal),
  suggestCharacterProfile: (payload: ProfileSuggestionRequest) => sendJson<ProfileSuggestionResult>("POST", "/api/characters/profile-suggestion", payload),
  startCharacterProfileSuggestion: (payload: ProfileSuggestionRequest) => sendJson<ProfileSuggestionJob>("POST", "/api/characters/profile-suggestion/jobs", payload),
  characterProfileSuggestionJob: (jobId: string) => request<ProfileSuggestionJob>(`/api/characters/profile-suggestion/jobs/${jobId}`),
  cancelCharacterProfileSuggestion: (jobId: string) => request<ProfileSuggestionJob>(`/api/characters/profile-suggestion/jobs/${jobId}/cancel`, { method: "POST" }),
  characterProfileSuggestionEvents: (jobId: string, onEvent: (event: ProgressEvent) => void, options?: { signal?: AbortSignal; lastEventId?: number }) => streamApiEvents(`/api/characters/profile-suggestion/jobs/${jobId}/events`, onEvent, options),
  suggestCharacterImagePrompt: (payload: ImagePromptSuggestionRequest, signal?: AbortSignal) => sendCancellableLlm<{ imagePrompt: string; usedLlm?: boolean; ignoredCustomFields?: string[]; warnings?: string[] }>("/api/characters/image-prompt-suggestion", payload, signal),
  generateLine: (lineId: string, quality: "turbo" | "fast" | "quality", interruptible = false, seed?: number, historyBaseRevision?: number, historyGroupId?: string) =>
    request<LineGenerationResult>(`/api/lines/${lineId}/generate`, {
      method: "POST",
      headers: { ...(historyBaseRevision !== undefined ? { "X-SCENA-History-Base-Revision": String(historyBaseRevision) } : {}), ...(historyGroupId ? { "X-SCENA-History-Group": historyGroupId } : {}) },
      body: JSON.stringify({ quality, interruptible, seed }),
    }),
  regenerateLine: (lineId: string, quality: "turbo" | "fast" | "quality", interruptible = false, targetTakeId?: string, historyBaseRevision?: number, historyGroupId?: string) =>
    request<LineGenerationResult>(`/api/lines/${lineId}/regenerate`, {
      method: "POST",
      headers: { ...(historyBaseRevision !== undefined ? { "X-SCENA-History-Base-Revision": String(historyBaseRevision) } : {}), ...(historyGroupId ? { "X-SCENA-History-Group": historyGroupId } : {}) },
      body: JSON.stringify({ quality, interruptible, targetTakeId }),
    }),
  cancelAutoRender: (lineId?: string) => request<{ cancelled: boolean }>("/api/lines/auto-render/cancel", { method: "POST", ...(lineId ? { body: JSON.stringify({ lineId }) } : {}) }),
  deleteTake: (lineId: string, takeId: string) =>
    request<StudioProject>(`/api/lines/${lineId}/takes/${takeId}`, {
      method: "DELETE",
    }),
  cleanupLineTakes: (lineIds: string[], mode: "unselected" | "all") => sendJson<StudioProject>("POST", "/api/lines/cleanup-takes", { line_ids: lineIds, mode }),
  changeLineCharacter: (lineId: string, characterId: string) => sendJson<StudioProject>("PATCH", `/api/lines/${lineId}/character`, { character_id: characterId }),
  switchCharacters: (mappings: Array<{ fromCharacterId: string; toCharacterId: string }>) =>
    sendJson<{ project: StudioProject; invalidatedLines: number }>("POST", "/api/project/switch-characters", {
      mappings: mappings.map((mapping) => ({
        from_character_id: mapping.fromCharacterId,
        to_character_id: mapping.toCharacterId,
      })),
    }),
  deleteLine: (sceneId: string, lineId: string) => request<StudioProject>(`/api/scenes/${sceneId}/lines/${lineId}`, { method: "DELETE" }),
  deleteLines: (lineIds: string[]) => sendJson<StudioProject>("POST", "/api/lines/batch-delete", { line_ids: lineIds }),
  deleteScene: (sceneId: string) => request<StudioProject>(`/api/scenes/${sceneId}`, { method: "DELETE" }),
  insertLine: (sceneId: string, beforeLineId?: string) => sendJson<StudioProject>("POST", `/api/scenes/${sceneId}/lines`, { before_line_id: beforeLineId ?? "" }),
  splitLine: (sceneId: string, lineId: string, offset: number) => sendJson<StudioProject>("POST", `/api/scenes/${sceneId}/lines`, { split_line_id: lineId, split_offset: offset }),
  addCueMember: (sceneId: string, lineId: string, characterId: string) => sendJson<StudioProject>("POST", `/api/scenes/${sceneId}/lines/${lineId}/cue-members`, { character_id: characterId }),
  mixCue: (sceneId: string, lineId: string) => request<{ audioUrl: string; durationSeconds: number; cueId: string; signature: string }>(`/api/scenes/${sceneId}/lines/${lineId}/cue-mix`, { method: "POST" }),
  mixOverlap: (leadingLineId: string, signal?: AbortSignal) =>
    request<{
      audioUrl: string;
      durationSeconds: number;
      preRollSeconds: number;
      postRollSeconds: number;
      followingGain: number;
      effectiveGapSeconds: number;
      signature: string;
      leadingLineIds: string[];
      followingLineIds: string[];
      diagnostics: {
        snapshotMs: number;
        queueWaitMs: number;
        hashMs: number;
        cacheHit: boolean;
        cacheLookupMs: number;
        nativeMs: number;
      };
    }>(`/api/lines/${leadingLineId}/overlap-mix`, { method: "POST", signal }),
  prepareDerivedAudio: () => request<{ projectKey: string; boundaries: string[] }>("/api/project/timeline/background", { method: "POST" }),
  prioritizeDerivedAudio: (leadingLineIds: string[]) => sendJson<{ projectKey: string; boundaries: Array<{ leadingLineId: string; status: string }> }>("POST", "/api/project/derived-audio/prioritize", { leading_line_ids: leadingLineIds.slice(0, 2) }),
  derivedAudioStatus: () => request<{ projectKey: string; boundaries: Array<{ leadingLineId: string; status: string }> }>("/api/project/derived-audio/status"),
  startPlaybackPreparation: (playbackId: string, boundaries: Array<{ leadingLineId: string; deadlineInMs: number }>) =>
    sendJson("POST", "/api/project/playback/start", {
      playback_id: playbackId,
      boundaries: boundaries.slice(0, 2).map((boundary) => ({ leading_line_id: boundary.leadingLineId, deadline_in_ms: boundary.deadlineInMs })),
    }),
  updatePlaybackPreparation: (playbackId: string, boundaries: Array<{ leadingLineId: string; deadlineInMs: number }>) =>
    sendJson("POST", "/api/project/playback/update", {
      playback_id: playbackId,
      boundaries: boundaries.slice(0, 2).map((boundary) => ({ leading_line_id: boundary.leadingLineId, deadline_in_ms: boundary.deadlineInMs })),
    }),
  stopPlaybackPreparation: (playbackId: string) => request(`/api/project/playback/${encodeURIComponent(playbackId)}/stop`, { method: "POST" }),
  clearAllTakes: () => request<StudioProject>("/api/project/clear-takes", { method: "POST" }),
  createNewProject: () => request<WorkspaceResult>("/api/project/new", { method: "POST" }),
  notifyInferenceInteraction: () => request<{ ok: boolean }>("/api/inference/interaction-lease", { method: "POST" }),
  suggestLineInsert: (payload: Record<string, unknown>) => sendJson<{ instruction: string }>("POST", "/api/lines/assistant/suggest", payload),
  generateLineInsert: (payload: Record<string, unknown>) => sendJson<StudioProject>("POST", "/api/lines/assistant/generate", payload),
  suggestScriptAssistant: (payload: Record<string, unknown>, signal?: AbortSignal) => sendCancellableLlm<{ instruction: string }>("/api/lines/assistant/suggest-v2", payload, signal),
  startScriptAssistantJob: (payload: Record<string, unknown>) => sendJson<ScriptAssistantJob>("POST", "/api/lines/assistant/jobs", payload),
  scriptAssistantJob: (jobId: string) => request<ScriptAssistantJob>(`/api/lines/assistant/jobs/${encodeURIComponent(jobId)}`),
  cancelScriptAssistantJob: (jobId: string) => request<ScriptAssistantJob>(`/api/lines/assistant/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }),
  applyScriptAssistantProposal: (proposalId: string, payload: ScriptAssistantApplyPayload) => sendJson<StudioProject>("POST", `/api/lines/assistant/proposals/${encodeURIComponent(proposalId)}/apply`, { proposal_id: proposalId, ...payload }),
  startAiJob: (payload: Record<string, unknown>) => sendJson<DraftJob>("POST", "/api/ai/jobs", payload),
  aiJob: (jobId: string) => request<DraftJob>(`/api/ai/jobs/${jobId}`),
  aiJobEvents: (jobId: string, onEvent: (event: ProgressEvent) => void, options?: { signal?: AbortSignal; lastEventId?: number }) => streamApiEvents(`/api/ai/jobs/${jobId}/events`, onEvent, options),
  cancelAiJob: (jobId: string) => request<DraftJob>(`/api/ai/jobs/${jobId}/cancel`, { method: "POST" }),
  llmSessionUsage: () => request<LlmSessionUsage>("/api/llm/session-usage"),
  resetLlmSessionUsage: () => request<LlmSessionUsage>("/api/llm/session-usage/reset", { method: "POST" }),
  startExportJob: () => sendJson<ExportJob>("POST", "/api/exports/jobs", { mode: "prepare" }),
  startExportBundle: (settings: { destinationDir: string; layout: "split" | "joined"; formats: Array<"wav" | "subtitle_txt" | "script_txt" | "srt" | "lab">; naming: Array<"sequence" | "cast" | "text" | "none">; scriptDelimiter: string; quoteDialogue: boolean; subtitleIncludeEmoji: boolean }) =>
    sendJson<ExportJob>("POST", "/api/exports/jobs", { mode: "bundle", ...settings }),
  exportJob: (jobId: string, afterUpdate = 0) => request<ExportJob>(`/api/exports/jobs/${jobId}?after_update=${afterUpdate}`),
  exportJobEvents: (jobId: string, onEvent: (event: ProgressEvent) => void, options?: { signal?: AbortSignal; lastEventId?: number }) => streamApiEvents(`/api/exports/jobs/${jobId}/events`, onEvent, options),
  cancelExportJob: (jobId: string) => request<ExportJob>(`/api/exports/jobs/${jobId}/cancel`, { method: "POST" }),
  cancelActiveExportJob: () => request<ExportJob>("/api/exports/jobs/cancel-active", { method: "POST" }),
  rhubarbStatus: () => request<RhubarbStatus>("/api/lipsync/rhubarb"),
  installRhubarb: () => request<RhubarbInstallJob>("/api/lipsync/rhubarb/install", { method: "POST" }),
  cancelRhubarbInstall: () => request<RhubarbInstallJob>("/api/lipsync/rhubarb/install/cancel", { method: "POST" }),
  deleteRhubarb: () => request<RhubarbStatus>("/api/lipsync/rhubarb", { method: "DELETE" }),
};
