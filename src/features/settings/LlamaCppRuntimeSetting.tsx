import { useEffect, useState } from "react";
import { api } from "../../api";
import { RuntimeManagerDialog, RuntimeRemovalSection } from "./RuntimeManagerParts";
import { errorMessage } from "../../api-failure";

type Status = Awaited<ReturnType<typeof api.llamaCppRuntime>>;

function RuntimeRow({ status, onDeleted }: { status: Status; onDeleted: () => void }) {
  const remove = async () => {
    await api.deleteLlamaCppRuntime(status.backend);
    onDeleted();
  };
  return (
    <RuntimeRemovalSection confirmKey={`llama-cpp-removal:${status.backend}`} confirmMessage="この実行基盤をPCから削除します。" onRemove={remove}>
      <h3>
        llama.cpp {status.version} · {status.backend === "cuda" ? "NVIDIA CUDA" : "CPU"}
      </h3>
      <p className="subtle">内蔵LLMモデルの追加時にSCENAが自動で導入します。</p>
    </RuntimeRemovalSection>
  );
}

export function LlamaCppRuntimeSetting({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={compact ? "settings-title-action" : "quiet-button"} onClick={() => setOpen(true)}>
        llama.cpp管理
      </button>
      {open && <RuntimeManager onClose={() => setOpen(false)} />}
    </>
  );
}

function RuntimeManager({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<Status[] | null>(null);
  const [backend, setBackend] = useState<"cuda" | "cpu">("cuda");
  const [message, setMessage] = useState("");
  const refresh = () =>
    void Promise.all([api.llamaCppRuntime(), api.llamaCppRuntime("cuda"), api.llamaCppRuntime("cpu")])
      .then(([selected, ...values]) => {
        setBackend(selected.backend);
        setItems(values.filter((item) => item.ready));
        setMessage("");
      })
      .catch((error: Error) => setMessage(error.message));
  const select = async (next: "cuda" | "cpu") => {
    setMessage("");
    try {
      const selected = await api.selectLlamaCppRuntime(next);
      setBackend(selected.backend);
    } catch (error) {
      setMessage(errorMessage(error));
    }
  };
  useEffect(refresh, []);
  return (
    <RuntimeManagerDialog title="llama.cpp管理" titleId="llama-management-title" description="実行基盤はモデル追加時に自動で導入されます。削除するには、先に内蔵LLMモデルをすべて削除してください。" message={message} onClose={onClose}>
      <label className="dialog-form-field">
        使用する実行基盤
        <select value={backend} onChange={(event) => void select(event.target.value as "cuda" | "cpu")}>
          <option value="cuda">NVIDIA CUDA（推奨）</option>
          <option value="cpu">CPU</option>
        </select>
        <small>次に内蔵LLMモデルを追加するとき、この実行基盤を自動で導入します。</small>
      </label>
      {!items && <p>読み込んでいます…</p>}
      {items?.length === 0 && <p>導入済みの実行基盤はありません。</p>}
      {items?.map((item) => (
        <RuntimeRow key={item.backend} status={item} onDeleted={refresh} />
      ))}
    </RuntimeManagerDialog>
  );
}
