import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { Character, CharacterProfile, ImagePromptPreferences, LlmConnection } from "../../types";
import { emptyImagePromptDraft, imagePromptDraftFromPreferences, imagePromptPreferencesFromDraft, imagePromptRequestFromDraft, type ImagePromptDraft } from "./imagePromptDraft";
import { imagePromptDraftBindings } from "./imagePromptDraftBindings";
import { errorMessage } from "../../api-failure";
import { useAiRun } from "../shared/useAiRun";

export function useCharacterImagePromptSuggestion({
  busy,
  onBusy,
  editing,
  onPromptReady,
}: {
  connection: LlmConnection;
  busy: string | null;
  onBusy: (value: string | null) => void;
  editing: Character | null;
  name: string;
  profile: string;
  profileDetails: () => CharacterProfile;
  onPromptReady: (imagePrompt: string, preferences: ImagePromptPreferences) => Promise<boolean>;
}) {
  const [editImagePrompt, setEditImagePrompt] = useState("");
  const [imagePromptSuggestionOpen, setImagePromptSuggestionOpen] = useState(false);
  const [imagePromptDraft, setImagePromptDraft] = useState(emptyImagePromptDraft);
  const [imagePromptSuggestionError, setImagePromptSuggestionError] = useState("");
  const suggestingImagePrompt = busy === "character-image-prompt-suggestion";
  // The run stops with its dialog (closed by any route, or unmounted with the page) and then applies nothing.
  const run = useAiRun<"image-prompt">();
  const { cancel } = run;
  useEffect(() => {
    if (!imagePromptSuggestionOpen || !editing) cancel();
  }, [imagePromptSuggestionOpen, editing, cancel]);
  // A save after the wait must use the project as it is then, not the one the click saw.
  const promptReady = useRef(onPromptReady);
  useEffect(() => {
    promptReady.current = onPromptReady;
  });
  function updateImagePromptField<K extends keyof ImagePromptDraft>(field: K, value: ImagePromptDraft[K]) {
    setImagePromptDraft((current) => ({ ...current, [field]: value }));
  }
  function loadCharacterImagePrompt(character: Character) {
    setEditImagePrompt(character.imagePrompt ?? "");
    setImagePromptSuggestionOpen(false);
    setImagePromptSuggestionError("");
    setImagePromptDraft(imagePromptDraftFromPreferences(character.imagePromptPreferences));
  }
  function imagePromptPreferences() {
    return imagePromptPreferencesFromDraft(imagePromptDraft);
  }
  async function suggestCharacterImagePrompt(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    setImagePromptSuggestionError("");
    onBusy("character-image-prompt-suggestion");
    try {
      const outcome = await run.run("image-prompt", (signal) => api.suggestCharacterImagePrompt(imagePromptRequestFromDraft(imagePromptDraft), signal));
      if (outcome.cancelled) return;
      const result = outcome.value;
      if (!(await promptReady.current(result.imagePrompt, imagePromptPreferences()))) return;
      setEditImagePrompt(result.imagePrompt);
      if (result.warnings?.length) setImagePromptSuggestionError(result.warnings.join("\n"));
      else setImagePromptSuggestionOpen(false);
    } catch (error) {
      setImagePromptSuggestionError(`画像用プロンプトを作成できませんでした: ${errorMessage(error)}`);
    } finally {
      onBusy(null);
    }
  }
  return {
    editImagePrompt,
    setEditImagePrompt,
    imagePromptSuggestionOpen,
    setImagePromptSuggestionOpen,
    imagePromptDraft,
    updateImagePromptField,
    imagePromptSuggestionError,
    setImagePromptSuggestionError,
    suggestingImagePrompt,
    loadCharacterImagePrompt,
    imagePromptPreferences,
    suggestCharacterImagePrompt,
    ...imagePromptDraftBindings(imagePromptDraft, updateImagePromptField),
  };
}
