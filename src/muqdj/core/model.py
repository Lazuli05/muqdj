"""MuQ-MuLan wrapper: audio clips or text in, unit-length 512-d vectors out.

MuQ-MuLan puts music and text into the same embedding space, so the same
vectors power "find similar tracks" and "find tracks matching a sentence".
"""

from __future__ import annotations

import os
import threading

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def pick_device(choice: str) -> str:
    import torch

    if choice == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    return choice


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
        self.model = MuQMuLan.from_pretrained(model_id).to(self.device).eval()
        self.dim = int(self.embed_text(["music"]).shape[1])

    def _autocast(self):
        import contextlib

        import torch

        if self.precision == "bf16":
            return torch.autocast(device_type="cuda", dtype=torch.bfloat16)
        return contextlib.nullcontext()

    def embed_audio(self, clips: np.ndarray) -> np.ndarray:
        """Embed a batch of equal-length clips, shape [batch, samples] at 24 kHz.

        ``MuQMuLan.forward`` loops over clips one at a time; calling the inner
        ``get_audio_latents`` with the whole batch keeps the GPU busy.
        """
        import torch

        with self.lock, torch.inference_mode():
            wavs = torch.from_numpy(np.ascontiguousarray(clips, dtype=np.float32)).to(self.device)
            with self._autocast():
                out = self.model.mulan_module.get_audio_latents(wavs).float()
            if not torch.isfinite(out).all():
                out = self.model.mulan_module.get_audio_latents(wavs).float()
        return _normalise(out.cpu().numpy())

    def embed_text(self, texts: list[str]) -> np.ndarray:
        import torch

        with self.lock, torch.inference_mode(), self._autocast():
            out = self.model(texts=texts)
        return _normalise(out.float().cpu().numpy())

    def unload(self):
        import torch

        del self.model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def _bf16_ok(device: str) -> bool:
    import torch

    return device.startswith("cuda") and torch.cuda.is_bf16_supported()


def _normalise(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)
