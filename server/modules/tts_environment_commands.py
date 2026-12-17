"""Bounded diagnostics for managed inference-environment installation."""
import codecs
import os
from server import subprocess_boundary as subprocess
import tempfile
import time
from pathlib import Path

import psutil

from server.modules.tts_windows_quantized_variants import CUDA_MINIMUM_CAPABILITY, cuda_compute_capability


class EnvironmentCommandError(subprocess.CalledProcessError):
    def __str__(self):
        return f"推論環境の構築に失敗しました（終了コード {self.returncode}）。\n{self.stderr}"


def _stop_environment_command(process):
    try:
        root = psutil.Process(process.pid)
        owned = [*reversed(root.children(recursive=True)), root]
        for child in owned:
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        _, remaining = psutil.wait_procs(owned, timeout=1)
        for child in remaining:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        _, remaining = psutil.wait_procs(remaining, timeout=1)
        if remaining:
            raise OSError("推論環境の構築プロセスを停止できませんでした。")
    except psutil.NoSuchProcess:
        pass
    except psutil.Error as error:
        raise OSError("推論環境の構築プロセスを停止できませんでした。") from error
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=1)


def _wait_environment_command(process, command, timeout, cancel, on_tick=None):
    deadline = time.monotonic() + timeout
    while True:
        if on_tick is not None:
            on_tick()
        if cancel is not None and cancel.is_set():
            raise InterruptedError
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, timeout)
        try:
            return process.wait(timeout=min(0.1, remaining))
        except subprocess.TimeoutExpired:
            continue


def _output_forwarder(reader, on_output):
    """Hand newly written output to on_output; the reader has its own offset, so the command's writes are untouched."""
    if on_output is None:
        return None
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def forward(final=False):
        text = decoder.decode(reader.read(), final=final)
        if text:
            on_output(text)

    return forward


def run_environment_command(command, *, timeout, env=None, cancel=None, on_output=None):
    if cancel is not None and cancel.is_set():
        raise InterruptedError
    # uv can produce large progress output; retain only its diagnostic tail in the job.
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "output.log"
        with log.open("wb") as diagnostics, log.open("rb") as reader:
            forward = _output_forwarder(reader, on_output)
            process = subprocess.Popen(command, env=env, stdout=diagnostics, stderr=diagnostics)
            try:
                returncode = _wait_environment_command(process, command, timeout, cancel, forward)
            finally:
                if process.poll() is None:
                    _stop_environment_command(process)
            if forward is not None:
                forward(final=True)
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            if returncode:
                reader.seek(max(0, log.stat().st_size - 6000))
                detail = reader.read().decode("utf-8", errors="replace").strip()
                raise EnvironmentCommandError(returncode, command, stderr=detail)


def windows_cuda_device() -> bool:
    if os.name != "nt":
        return False
    import ctypes
    try:
        driver = ctypes.WinDLL("nvcuda.dll")
        count = ctypes.c_int()
        return driver.cuInit(0) == 0 and driver.cuDeviceGetCount(ctypes.byref(count)) == 0 and count.value > 0
    except (OSError, AttributeError):
        return False


def inference_install_options():
    if os.name != "nt":
        return [], None
    if windows_cuda_device():
        capability = cuda_compute_capability()
        if capability is None or capability[0] * 10 + capability[1] >= CUDA_MINIMUM_CAPABILITY:
            return ["--extra", "cu128"], "cuda-fp32-v1"
    return [], "cpu-fp32-v1"
