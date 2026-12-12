"""Qwen como backend: Qwen3-4B en GPU en el Space (ZeroGPU), Qwen3-1.7B en CPU en local (llama.cpp).

Las dos variantes reciben un prompt ChatML ya construido (mismo texto en ambos casos) y exponen:
- `completar(prompt, max_tokens, stop)`: texto completo, sin muestreo (para el tool calling);
- `stream(prompt, max_tokens)`: la respuesta redactada, en trozos.
`ASK_INE_LLM=off` desactiva el modelo (tests, o si no hay memoria): todo sigue funcionando con reglas.
"""

from __future__ import annotations

import os
import threading
from typing import Iterator

try:  # solo existe en un Space con ZeroGPU
    import spaces
except ImportError:
    spaces = None

GPU_MODEL = "Qwen/Qwen3-4B"
CPU_REPO, CPU_FILE = "Qwen/Qwen3-1.7B-GGUF", "Qwen3-1.7B-Q8_0.gguf"
ACTIVO = os.environ.get("ASK_INE_LLM", "on") != "off"
NOMBRE = ("Qwen3-4B en GPU (ZeroGPU)" if spaces else "Qwen3-1.7B en CPU (llama.cpp)") if ACTIVO else "sin modelo"


def _cortar(texto: str, stop: list[str]) -> str:
    for s in stop:
        if s in texto:
            texto = texto[: texto.index(s)]
    return texto


if ACTIVO and spaces:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

    _tok = AutoTokenizer.from_pretrained(GPU_MODEL)
    _model = AutoModelForCausalLM.from_pretrained(GPU_MODEL, torch_dtype=torch.bfloat16).to("cuda")

    @spaces.GPU(duration=20)
    def completar(prompt: str, max_tokens: int = 160, stop: list[str] | None = None) -> str:
        inputs = _tok(prompt, return_tensors="pt").to("cuda")
        out = _model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
        return _cortar(_tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=False), stop or [])

    @spaces.GPU(duration=30)
    def stream(prompt: str, max_tokens: int = 350) -> Iterator[str]:
        inputs = _tok(prompt, return_tensors="pt").to("cuda")
        streamer = TextIteratorStreamer(_tok, skip_prompt=True, skip_special_tokens=True)
        threading.Thread(target=_model.generate, kwargs=dict(
            **inputs, streamer=streamer, max_new_tokens=max_tokens, do_sample=True, temperature=0.7, top_p=0.8,
        )).start()
        yield from streamer

elif ACTIVO:
    _llm = None
    _lock = threading.Lock()

    def _local():
        global _llm
        with _lock:
            if _llm is None:
                from huggingface_hub import hf_hub_download
                from llama_cpp import Llama

                _llm = Llama(hf_hub_download(CPU_REPO, CPU_FILE), n_ctx=4096, n_threads=os.cpu_count() or 2,
                             verbose=False)
        return _llm

    def completar(prompt: str, max_tokens: int = 160, stop: list[str] | None = None) -> str:
        out = _local().create_completion(prompt, max_tokens=max_tokens, temperature=0, stop=stop or [])
        return out["choices"][0]["text"]

    def stream(prompt: str, max_tokens: int = 350) -> Iterator[str]:
        for chunk in _local().create_completion(prompt, max_tokens=max_tokens, temperature=0.7, top_p=0.8,
                                                stop=["<|im_end|>"], stream=True):
            yield chunk["choices"][0]["text"]

    def precargar() -> None:
        # Síncrono y antes de arrancar Gradio: cargar llama.cpp en un hilo mientras arranca el servidor
        # tumba el proceso en Windows sin ningún mensaje.
        _local()

else:
    completar = stream = None

if "precargar" not in globals():
    def precargar() -> None:  # en GPU se carga al importar; sin modelo, nada
        return None
