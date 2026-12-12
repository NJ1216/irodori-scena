import { useState } from "react";
import { api } from "../../api";
import type { OmlxRuntime, OmlxRuntimeStatus } from "../../types";
import { formatGb } from "../shared/formatBytes";
import { RuntimeManagerDialog, RuntimeRemovalSection } from "./RuntimeManagerParts";
import { useSequentialPolling } from "../shared/useSequentialPolling";
import { errorMessage } from "../../api-failure";

function RuntimeRow({ item, onRefresh }: { item: OmlxRuntime; onRefresh: () => void }) {
  const remove = async () => {
    await api.deleteOmlxRuntime(item.id);
    onRefresh();
  };
  return (
    <RuntimeRemovalSection confirmKey={`omlx-removal:${item.id}`} confirmMessage="この実行基盤をMacから削除します。" disabled={!!item.deletionBlockedReason} onRemove={remove}>
      <h3>
        {item.displayName} · {item.omlxVersion}
      </h3>
      <p className="subtle">
        {item.source === "scena" ? "SCENA構成" : item.source === "github-release" ? "公開リリース" : "既存環境"} · {formatGb(item.diskBytes)}
      </p>
      <p>{item.usedByModels?.map((model) => model.displayName).join("、") || "未使用"}</p>
      <p className="subtle">{item.deletionBlockedReason}</p>
    </RuntimeRemovalSection>
  );
}

export function OmlxRuntimeSetting({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={compact ? "settings-title-action" : "quiet-button"} onClick={() => setOpen(true)}>
        oMLX管理
      </button>
      {open && <RuntimeManager onClose={() => setOpen(false)} />}
    </>
  );
}

function RuntimeManager({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<OmlxRuntimeStatus | null>(null);
  const [message, setMessage] = useState("");
  const refresh = () =>
    void api
      .omlxRuntimes()
      .then(setStatus)
      .catch((error: Error) => setMessage(error.message));
  useSequentialPolling({
    enabled: true,
    intervalMs: 2000,
    poll: api.omlxRuntimes,
    onResult: (next) => {
      setStatus(next);
      setMessage("");
    },
    onError: (error) => setMessage(errorMessage(error)),
    errorPolicy: "retry",
  });
  return (
    <RuntimeManagerDialog title="oMLX管理" titleId="omlx-management-title" description="実行基盤をモデル間で共有しています。使用する版はモデル詳細から変更できます。" message={message} onClose={onClose}>
      {!status && <p>読み込んでいます…</p>}
      {status?.installedRuntimes.length === 0 && <p>導入済みの実行基盤はありません。</p>}
      {status?.installedRuntimes.map((item) => (
        <RuntimeRow key={item.id} item={item} onRefresh={refresh} />
      ))}
    </RuntimeManagerDialog>
  );
}
