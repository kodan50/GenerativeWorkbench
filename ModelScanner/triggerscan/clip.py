"""CLIP text encoders (L for SD 1.5 and SDXL, G for SDXL) and kohya LoRA weights, on the Vulkan operations in vk.py."""
import json
from pathlib import Path

import numpy as np

import vk

LAYERS, HEADS = 12, 12


TYPES = {"F64": "<f8", "F32": "<f4", "F16": "<f2", "BF16": "<u2",
         "I64": "<i8", "I32": "<i4", "I16": "<i2", "I8": "i1", "U8": "u1"}


def load(path, prefix=""):
    """The tensors named prefix... (prefix removed) of a safetensors file, as float32 numpy. The stored metadata is not read.

    Read by hand because numpy has no bfloat16, which some LoRAs use."""
    out = {}
    with open(path, "rb") as f:
        size = int.from_bytes(f.read(8), "little")
        head = json.loads(f.read(size))
        head.pop("__metadata__", None)
        for key, entry in head.items():
            if not key.startswith(prefix):
                continue
            kind = entry["dtype"]
            if kind not in TYPES:
                raise SystemExit(f"{Path(path).name}: unsupported number type {kind}")
            start, end = entry["data_offsets"]
            f.seek(8 + size + start)
            data = np.frombuffer(f.read(end - start), dtype=TYPES[kind])
            if kind == "BF16":               # the top half of a float32
                data = (data.astype(np.uint32) << 16).view(np.float32)
            out[key.removeprefix(prefix)] = data.astype(np.float32).reshape(entry["shape"])
    return out


def lora_deltas(path, prefix="lora_te_"):
    """{module name such as text_model_encoder_layers_0_mlp_fc1: weight change}."""
    tensors = load(path)
    deltas = {}
    for key in tensors:
        if key.startswith(prefix) and key.endswith(".lora_down.weight"):
            name = key[:-len(".lora_down.weight")]
            down, up = tensors[key], tensors[name + ".lora_up.weight"]
            alpha = tensors.get(name + ".alpha")
            scale = 1.0 if alpha is None else float(alpha.reshape(-1)[0]) / down.shape[0]
            deltas[name[len(prefix):]] = (up.reshape(up.shape[0], -1) @ down.reshape(down.shape[0], -1)) * scale
    return deltas


class TextEncoder:
    def __init__(self, gpu, source, heads=HEADS, gelu="quick_gelu", prefix=""):
        """source: a .safetensors file, or a folder holding one. prefix: where the encoder is inside it."""
        self.gpu, self.heads, self.gelu = gpu, heads, gelu
        source = Path(source)
        path = next(source.glob("*.safetensors")) if source.is_dir() else source
        w = {k.removeprefix("text_model."): v for k, v in load(path, prefix).items()}
        self.tokens = w["embeddings.token_embedding.weight"]
        self.positions = w["embeddings.position_embedding.weight"]
        self.base, self.linear, self.norm = {}, {}, {}
        try:
            for key, value in w.items():
                if key.endswith(".weight") and value.ndim == 2 and key.startswith("encoder."):
                    name = "text_model_" + key[:-len(".weight")].replace(".", "_")
                    self.base[name] = value                               # [out, in], as stored
                    self.linear[name] = (gpu.matrix(value.T), gpu.matrix(w[key[:-len("weight")] + "bias"]))
            for key in w:
                if "layer_norm" in key and key.endswith(".weight"):
                    name = key[:-len(".weight")]
                    self.norm[name] = (gpu.matrix(w[key]), gpu.matrix(w[name + ".bias"]))
        except BaseException:
            self.release()   # a card too small for it must get the memory back
            raise
        self.changed = set()
        self.layers = 1 + max(int(k.split(".")[2]) for k in w if k.startswith("encoder.layers."))
        self.width = self.tokens.shape[1]

    def patch(self, deltas, strength=1.0):
        """Add a LoRA's changes; patch({}) restores the original weights.

        The weights are changed where they are: a second copy would not fit beside SDXL's on an 8 GB card."""
        for name in self.changed:
            self.gpu.write(self.linear[name][0], self.base[name].T)
        self.changed = set()
        for name, d in deltas.items():
            if name in self.base:
                self.gpu.write(self.linear[name][0], (self.base[name] + strength * d).T)
                self.changed.add(name)

    def release(self):
        """Give the graphics card's memory back; the encoder cannot be used after this."""
        self.gpu.flush()
        for pair in [*self.linear.values(), *self.norm.values()]:
            for matrix in pair:
                matrix.buffer.destroy()
        self.linear, self.norm, self.base = {}, {}, {}

    def _linear(self, name, x):
        gpu = self.gpu
        weight, bias = self.linear[name]
        return gpu.matmul(x, weight, bias)

    def __call__(self, ids, seen=None, stop=None, normalize=True):
        """ids [batch, length] -> (states after layer 11 ["clip skip 2"], after final norm) as numpy.

        seen: dict to receive each linear layer's input, [batch * length, width], keyed by module name."""
        gpu = self.gpu
        batch, length = ids.shape
        x = gpu.matrix((self.tokens[ids] + self.positions[:length]).reshape(batch * length, -1))
        skip = None
        for layer in range(self.layers):
            at = f"encoder.layers.{layer}"
            name = f"text_model_encoder_layers_{layer}"

            def linear(part, value):
                if seen is not None:
                    seen[f"{name}_{part}"] = value
                return self._linear(f"{name}_{part}", value)

            h = gpu.layernorm(x, *self.norm[at + ".layer_norm1"])
            q, k, v = (linear(f"self_attn_{p}", h) for p in ("q_proj", "k_proj", "v_proj"))
            x = gpu.add(x, linear("self_attn_out_proj", gpu.attention(q, k, v, length, self.heads)))
            h = gpu.layernorm(x, *self.norm[at + ".layer_norm2"])
            x = gpu.add(x, linear("mlp_fc2", getattr(gpu, self.gelu)(linear("mlp_fc1", h))))
            if layer == self.layers - 2:
                skip = x
            gpu.wait()   # without this a whole batch's working buffers pile up: too much for a 4 GB card
            if stop == layer:
                break
        final = None
        if normalize:
            final = gpu.read(gpu.layernorm(skip, *self.norm["final_layer_norm"])).reshape(batch, length, -1)
        return gpu.read(skip).reshape(batch, length, -1), final
