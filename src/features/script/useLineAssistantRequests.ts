import { api } from "../../api";
import type { StudioProject } from "../../types";
import type { ProjectEditSession } from "../studio/projectEditSession";
import type { ScriptAssistantJob } from "./scriptAssistantTypes";
import { errorMessage } from "../../api-failure";
import { useAiLanded, useAiRun } from "../shared/useAiRun";

type Model = {
  projectSession: Pick<ProjectEditSession, "save" | "runServer" | "requestProject">;
  validate: () => boolean;
  payload: () => Parameters<typeof api.startScriptAssistantJob>[0];
  instruction: string;
  setInstruction: (value: string) => void;
  job: ScriptAssistantJob | null;
  setJob: (job: ScriptAssistantJob | null) => void;
  acceptedRows: Set<string>;
  acceptedGroups: Set<string>;
  onBusy: (value: string | null) => void;
  onNotice: (message: string) => void;
  onGenerated: (project: StudioProject) => void;
};
export function useLineAssistantRequests(model: Model) {
  const { projectSession, validate, payload, instruction, setInstruction, job, setJob, acceptedRows, acceptedGroups, onBusy, onNotice, onGenerated } = model;
  const refineRun = useAiRun<"random" | "refine">();
  const refineLanded = useAiLanded();
  async function startGeneration() {
    if (!validate()) return;
    onBusy("script-assistant-generate");
    setJob(null);
    try {
      if (!(await projectSession.save())) return onBusy(null);
      const next = await projectSession.runServer(() => api.startScriptAssistantJob(payload()));
      if (next) setJob(next);
    } catch (error) {
      onBusy(null);
      onNotice(`台本を提案できませんでした: ${errorMessage(error)}`);
    }
  }
  async function refine(sourceInstruction = instruction) {
    if (!validate()) return;
    const randomIdea = !sourceInstruction.trim();
    onBusy("script-assistant-refine");
    try {
      const outcome = await refineRun.run(randomIdea ? "random" : "refine", async (signal) => {
        if (!(await projectSession.save()) || signal.aborted) return undefined;
        // A cancel pressed while this waits in the project queue must keep the request from starting.
        return projectSession.runServer(async () => {
          signal.throwIfAborted();
          return api.suggestScriptAssistant({ ...payload(), instruction: sourceInstruction }, signal);
        });
      });
      if (outcome.cancelled || !outcome.value) return;
      setInstruction(outcome.value.instruction);
      refineLanded.pulse();
      onNotice(randomIdea ? "前後の文脈から台本内容案を入力しました。" : "アイディアを台本の文脈に合わせて広げました。");
    } catch (error) {
      onNotice(`要望を校正できませんでした: ${errorMessage(error)}`);
    } finally {
      onBusy(null);
    }
  }
  async function applyProposal() {
    if (!job?.proposalId || !job.sourceSignature) return;
    onBusy("script-assistant-apply");
    try {
      const next = await projectSession.requestProject(() =>
        api.applyScriptAssistantProposal(job.proposalId!, {
          source_signature: job.sourceSignature!,
          accepted_row_ids: [...acceptedRows],
          accepted_group_ids: [...acceptedGroups],
        }),
      );
      if (next) onGenerated(next);
    } catch (error) {
      onNotice(`提案を適用できませんでした: ${errorMessage(error)}`);
    } finally {
      onBusy(null);
    }
  }
  return { startGeneration, refine, applyProposal, refineRun: { key: refineRun.runningKey, landed: refineLanded.landed, onCancel: refineRun.cancel } };
}
