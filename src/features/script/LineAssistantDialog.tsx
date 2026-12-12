import { api } from "../../api";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { useInlineValidation } from "../shared/useInlineValidation";
import { useLineAssistantRequests } from "./useLineAssistantRequests";
import type { LlmConnection, StudioProject } from "../../types";
import { type LineAssistantTarget } from "../studio/types";
import { DialogHeader } from "../shared/overlays";
import { ScriptAssistantPreview } from "./ScriptAssistantPreview";
import { ScriptAssistantSettings } from "./ScriptAssistantSettings";
import { buildLineAssistantPayload, lineAssistantValidationMessage } from "./lineAssistantModel";
import { LineAssistantFooter, LineAssistantProgress } from "./LineAssistantParts";
import { useLineAssistantForm } from "./useLineAssistantForm";
import { useLineAssistantRunOwnership } from "./useLineAssistantRunOwnership";
import { useScriptAssistantPolling } from "./useScriptAssistantPolling";
import { errorMessage } from "../../api-failure";

export function LineAssistantDialog({
  project,
  projectSession,
  connection,
  connectionReady,
  target,
  busy,
  onBusy,
  onClose,
  onGenerated,
  onNotice,
}: {
  project: StudioProject;
  projectSession: Parameters<typeof useLineAssistantRequests>[0]["projectSession"];
  connection: LlmConnection;
  connectionReady: boolean;
  target: LineAssistantTarget;
  busy: string | null;
  onBusy: (value: string | null) => void;
  onClose: () => void;
  onGenerated: (project: StudioProject) => void;
  onNotice: (text: string) => void;
}) {
  const form = useLineAssistantForm(project, target);
  const { expressionControl } = useModelCapabilities();
  const { job, setJob, acceptedRows, acceptedGroups } = form;
  const insert = target.kind === "insert";
  const payload = () => buildLineAssistantPayload(project, target, form, expressionControl);
  const running = useScriptAssistantPolling({ job, setJob, setAcceptedRows: form.setAcceptedRows, setAcceptedGroups: form.setAcceptedGroups, onBusy, onNotice });

  const validation = useInlineValidation();
  const validate = () => {
    const message = lineAssistantValidationMessage(form, connection, connectionReady);
    if (message) validation.report(message);
    else validation.clear();
    return !message;
  };

  const { startGeneration, refine, applyProposal, refineRun } = useLineAssistantRequests({ projectSession, validate, payload, instruction: form.instruction, setInstruction: form.setInstruction, job, setJob, acceptedRows, acceptedGroups, onBusy, onNotice, onGenerated });

  const ownership = useLineAssistantRunOwnership({ job, running, busy, onBusy });

  async function close() {
    if (running && job) await api.cancelScriptAssistantJob(job.id).catch(() => undefined);
    ownership.markJobCancelled(); // the unmount that follows must not cancel it a second time
    refineRun.onCancel();
    onBusy(null);
    onClose();
  }

  async function cancelGeneration() {
    if (!job) return;
    try {
      setJob(await api.cancelScriptAssistantJob(job.id));
    } catch (error) {
      onNotice(`生成をキャンセルできませんでした: ${errorMessage(error)}`);
    }
  }

  const preview = job?.status === "completed" && job.groups;
  if (running && job) return <LineAssistantProgress job={job} insert={insert} onCancel={cancelGeneration} onDismiss={() => void close()} />;
  return (
    <div className="modal-backdrop">
      <section className={`modal line-assistant-modal${insert ? " is-insert" : ""}`} role="dialog" aria-modal="true" aria-label="AIで台本を編集">
        <DialogHeader eyebrow="AI SCRIPT EDIT" title={insert ? "発話行を挿入" : "選択行を書き直す"} />
        {preview ? (
          <ScriptAssistantPreview groups={job.groups!} characters={project.characters} acceptedRows={acceptedRows} acceptedGroups={acceptedGroups} onRowsChange={form.setAcceptedRows} onGroupsChange={form.setAcceptedGroups} expressionControl={job.freeTagCount === undefined ? "emoji" : "tags"} />
        ) : (
          <ScriptAssistantSettings
            target={target}
            project={project}
            onTargetLineIds={form.changeTargetLineIds}
            characters={form.settingsCharacters}
            operation={form.operation}
            targetLines={form.displayedTargetLines}
            rewriteMode={form.rewriteMode}
            onRewriteMode={form.changeRewriteMode}
            characterIds={form.characterIds}
            onCharacterIds={form.setCharacterIds}
            requiredSpeakerIds={form.requiredSpeakerIds}
            fixedCount={form.fixedCount}
            targetLineCount={form.targetLines.length}
            targetKind={form.targetKind}
            onTargetKind={form.setTargetKind}
            lineCount={form.lineCount}
            onLineCount={form.setLineCount}
            minutes={form.minutes}
            onMinutes={form.setMinutes}
            instruction={form.instruction}
            onInstruction={form.setInstruction}
            castSettings={form.castSettings}
            onCastSetting={form.changeCastSetting}
            simultaneousCues={form.simultaneousCues}
            onSimultaneousCues={form.setSimultaneousCues}
            overlappingSpeech={form.overlappingSpeech}
            onOverlappingSpeech={form.setOverlappingSpeech}
            performance={form.performance}
            onPerformance={form.setPerformance}
            sparse={form.sparse}
            busy={Boolean(busy)}
            refineRun={refineRun}
            onRefine={() => void refine()}
            onSuggestRandom={() => void refine("")}
            onGenerate={() => void startGeneration()}
          />
        )}
        <LineAssistantFooter
          error={preview ? "" : validation.formError}
          preview={Boolean(preview)}
          running={running}
          insert={insert}
          busy={busy}
          canApply={acceptedRows.size > 0 || acceptedGroups.size > 0}
          onClose={() => void close()}
          onBackToSettings={() => setJob(null)}
          onApply={() => void applyProposal()}
          onGenerate={() => void startGeneration()}
        />
      </section>
    </div>
  );
}
