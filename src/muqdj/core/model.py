"""MuQ-MuLan wrapper: audio clips or text in, unit-length 512-d vectors out.

MuQ-MuLan puts music and text into the same embedding space, so the same
vectors power "find similar tracks" and "find tracks matching a sentence".
"""

from __future__ import annotations

import logging
import os
import threading

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

log = logging.getLogger("muqdj.core.model")


def pick_device(choice: str) -> str:
    import torch

    if choice == "auto":
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    return choice


def vram_stats() -> tuple[int, int] | None:
    """Return ``(used_bytes, total_bytes)`` on the active CUDA device, or None."""
    try:
        import torch

        if not torch.cuda.is_available():
            return None
        free_b, total_b = torch.cuda.mem_get_info()
        return int(total_b - free_b), int(total_b)
    except Exception:
        return None


class MulanModel:
    def __init__(self, model_id: str, device: str = "auto", precision: str = "bf16"):
        import warnings

        import transformers
        from muq import MuQMuLan

        transformers.logging.set_verbosity_error()
        warnings.filterwarnings("ignore", category=FutureWarning)
        warnings.filterwarnings("ignore", category=UserWarning, module="huggingface_hub")
        self.model_id = model_id
        self.device = pick_device(device)
        self.precision = "bf16" if precision == "bf16" and _bf16_ok(self.device) else "fp32"
        self.lock = threading.Lock()
        self._unloaded = False
        self.model = MuQMuLan.from_pretrained(model_id).to(self.device).eval()
        self.dim = int(self.embed_text(["music"]).shape[1])

    def _autocast(self):
        import contextlib

        import torch

        if self.precision == "bf16":
            return torch.autocast(device_type="cuda", dtype=torch.bfloat16)
        return contextlib.nullcontext()

    def _run_audio_chunk(self, clips: np.ndarray) -> np.ndarray:
        import torch

        wavs = torch.from_numpy(np.ascontiguousarray(clips, dtype=np.float32)).to(self.device)
        with self._autocast():
            out = self.model.mulan_module.get_audio_latents(wavs).float()
        if not torch.isfinite(out).all():
            log.warning("Non-finite audio latents under %s; retrying chunk in fp32", self.precision)
            out = self.model.mulan_module.get_audio_latents(wavs).float()
        arr = out.cpu().numpy()
        if not np.isfinite(arr).all():
            raise RuntimeError("Model produced non-finite (NaN/Inf) audio embedding")
        return _normalise(arr)

    def embed_audio(self, clips: np.ndarray) -> np.ndarray:
        """Embed a batch of equal-length clips, shape [batch, samples] at 24 kHz.

        Automatically recovers from CUDA out-of-memory errors by emptying the
        allocator cache and recursively splitting the batch down to size 1.
        """
        import torch

        if len(clips) == 0:
            return np.zeros((0, self.dim), dtype=np.float32)

        with self.lock, torch.inference_mode():
            if self._unloaded or self.model is None:
                raise RuntimeError("Model has been unloaded")
            return self._embed_with_oom_backoff(clips)

    def _embed_with_oom_backoff(self, clips: np.ndarray) -> np.ndarray:
        import torch

        try:
            return self._run_audio_chunk(clips)
        except torch.cuda.OutOfMemoryError:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            if len(clips) <= 1:
                raise
            mid = len(clips) // 2
            log.warning("CUDA OOM on batch of %d clips; backing off to %d + %d", len(clips), mid, len(clips) - mid)
            left = self._embed_with_oom_backoff(clips[:mid])
            right = self._embed_with_oom_backoff(clips[mid:])
            return np.concatenate([left, right], axis=0)

    def embed_text(self, texts: list[str]) -> np.ndarray:
        import torch

        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)

        with self.lock, torch.inference_mode():
            if self._unloaded or self.model is None:
                raise RuntimeError("Model has been unloaded")
            with self._autocast():
                out = self.model(texts=texts)
            arr = out.float().cpu().numpy()
            if not np.isfinite(arr).all():
                out = self.model(texts=texts)
                arr = out.float().cpu().numpy()
            if not np.isfinite(arr).all():
                raise RuntimeError("Model produced non-finite (NaN/Inf) text embedding")
        return _normalise(arr)

    def unload(self):
        import torch

        with self.lock:
            if self._unloaded:
                return
            self._unloaded = True
            self.model = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()


def _bf16_ok(device: str) -> bool:
    import torch

    return device.startswith("cuda") and torch.cuda.is_bf16_supported()


def _normalise(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=-1, keepdims=True)
    return (x / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)
