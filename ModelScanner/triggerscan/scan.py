"""The dictionary scan on Vulkan: how strongly does a LoRA react to each English word?

No images are made. SD 1.5 and SDXL; any graphics card with Vulkan.
"""
import gc
import json
import re
from pathlib import Path

import numpy as np
import wgpu
from safetensors import safe_open
from transformers import CLIPTokenizer

import clip
import lib
import vk

TEMPLATES = ["{}", "a photo of {}", "a painting of a {}", "a landscape containing {}"]
BATCH, CHUNK = 256, 4096


def lower_median(stack):
    """The middle value as torch.median picks it (the lower one of an even number)."""
    return np.sort(stack, axis=0)[(len(stack) - 1) // 2]


def top_directions(change, width):
    """The two strongest input directions of a layer's change, as columns (padded to 4)."""
    top = np.zeros((width, 4), dtype=np.float32)
    top[:, :2] = np.linalg.svd(change, full_matrices=False)[2][:2].T
    return top


def diffusers_name(name):
    """Older LoRA files name SDXL layers differently; translate the attention ones."""
    blocks = {"input_blocks_4_1": "down_blocks_1_attentions_0", "input_blocks_5_1": "down_blocks_1_attentions_1",
              "input_blocks_7_1": "down_blocks_2_attentions_0", "input_blocks_8_1": "down_blocks_2_attentions_1",
              "middle_block_1": "mid_block_attentions_0"}
    for i in range(6):
        blocks[f"output_blocks_{i}_1"] = f"up_blocks_{i // 3}_attentions_{i % 3}"
    for old, new in blocks.items():
        name = name.replace(f"_{old}_", f"_{new}_")
    return name


def checkpoint_name(name):
    """Where a single-file SD checkpoint keeps the layer a LoRA calls name."""
    def block(m):
        side, i, j = m[1], int(m[2]), int(m[3])
        return f"input_blocks_{3 * i + j + 1}_1" if side == "down" else f"output_blocks_{3 * i + j}_1"
    name = re.sub(r"(down|up)_blocks_(\d+)_attentions_(\d+)", block, name)
    return "model_diffusion_model_" + name.replace("mid_block_attentions_0", "middle_block_1")


def cross_attention(unet_file, path, translate=lambda n: n, stored=lambda n: n):
    """(base weight, change) for every attn2 to_k and to_v the LoRA touches, in name order."""
    changes = {translate("lora_unet_" + n)[len("lora_unet_"):]: d
               for n, d in clip.lora_deltas(path, "lora_unet_").items()}
    pairs = {"k": [], "v": []}
    with safe_open(str(unet_file), framework="np") as f:
        lookup = {k[:-len(".weight")].replace(".", "_"): k for k in f.keys() if k.endswith(".weight")}
        for name in sorted(n for n in changes if n.endswith(("attn2_to_k", "attn2_to_v"))):
            pairs[name[-1]].append((f.get_tensor(lookup[stored(name)]).astype(np.float32), changes[name]))
    return pairs["k"], pairs["v"]


def tokenizer():
    return CLIPTokenizer.from_pretrained(lib.SD15 / "tokenizer")   # SDXL uses the same words


def vocabulary(tok, min_length=3):
    """Every whole English-looking word the tokenizer stores as a single token."""
    words = (t[:-4] for t in tok.get_vocab() if t.endswith("</w>"))
    return sorted(w for w in words if len(w) >= min_length and re.fullmatch(r"[a-z]+", w))


class Scanner:
    def __init__(self):
        self.tok = tokenizer()
        self.gpu = vk.Gpu()

    def _by_length(self, prompts):
        """Prompts of one length run together, so no padding is needed."""
        ids = self.tok(prompts).input_ids
        lengths = np.array([len(i) for i in ids])
        for length in np.unique(lengths):
            rows = np.flatnonzero(lengths == length)
            for start in range(0, len(rows), BATCH):
                part = rows[start:start + BATCH]
                yield part, np.array([ids[i] for i in part])


class SD15(Scanner):
    def __init__(self):
        super().__init__()
        self.te = clip.TextEncoder(self.gpu, lib.CHECKPOINT, prefix="cond_stage_model.transformer.")
        self.words = vocabulary(self.tok)
        self.bases = None

    def encode(self, words):
        """For every template: (state at the last word, state at end-of-text), [N, 768] each."""
        out = {}
        for template in TEMPLATES:
            last, end = np.zeros((2, len(words), 768), dtype=np.float32)
            for part, ids in self._by_length([template.format(w) for w in words]):
                _, final = self.te(ids, stop=clip.LAYERS - 2)
                last[part], end[part] = final[:, -2], final[:, -1]
            out[template] = (last, end)
        return out

    def scan(self, path, words=None, bases=None):
        """{score name: one number per word}. words: your own list instead of the dictionary.
        bases: encode(words), if the caller already has it."""
        gpu, te = self.gpu, self.te
        if words is None:
            self.bases = self.bases or self.encode(self.words)
            words, bases = self.words, self.bases
        else:
            bases = bases or self.encode(words)
        deltas = clip.lora_deltas(path)
        te.patch(deltas)
        tuned = self.encode(words) if te.changed else None
        te.patch({})

        keys, values = cross_attention(lib.CHECKPOINT, path, stored=checkpoint_name)
        keys = [gpu.matrix(d.T) for _, d in keys]
        layers = [(gpu.matrix(d.T), gpu.matrix(w.T), gpu.matrix((w + d).T), gpu.matrix(top_directions(d, 768)))
                  for w, d in values]

        per_template = {}
        for template in TEMPLATES:
            hb, eb = bases[template]
            hl, el = tuned[template] if tuned else (hb, eb)
            out = {}
            if tuned:
                out["te_shift_word"] = np.linalg.norm(hl - hb, axis=1)
                out["te_shift_end"] = np.linalg.norm(el - eb, axis=1)
            parts = {}
            for start in range(0, len(words), CHUNK):
                cut = slice(start, start + CHUNK)
                for suffix, state, after in (("word", hb[cut], hl[cut]), ("end", eb[cut], el[cut])):
                    x, y = gpu.matrix(state), gpu.matrix(after)
                    unit = gpu.matrix(state / np.linalg.norm(state, axis=1, keepdims=True))
                    product, svd, full = [], 0, 0
                    for kd, (vd, w, wd, top) in zip(keys, layers):
                        product.append(gpu.norms(gpu.matmul(x, kd)) * gpu.norms(gpu.matmul(x, vd)))
                        two = gpu.read(gpu.matmul(unit, top))[:, :2]
                        svd = svd + (two ** 2).prod(axis=1)
                        before = gpu.matmul(x, w)
                        full = full + gpu.norms(gpu.matmul(y, wd), before) / gpu.norms(before)
                    if keys:
                        name = "unet_tokenscanner" if suffix == "word" else "unet_end"
                        parts.setdefault(name, []).append(lower_median(np.stack(product)))
                        name = "unet_svd_top2" if suffix == "word" else "unet_svd_end"
                        parts.setdefault(name, []).append(svd / len(layers))
                        parts.setdefault(f"full_{suffix}", []).append(full / len(layers))
            out.update({name: np.concatenate(v) for name, v in parts.items()})
            for name, value in out.items():
                per_template.setdefault(name, []).append(value)
        return {name: lower_median(np.stack(v)).tolist() for name, v in per_template.items()}


class SDXL(Scanner):
    """Results without any LoRA are computed once and kept in out/sdxl_base.npz.

    The two text encoders take about 3.3 GB of the card together, which a 4 GB card just manages. Where they do
    not both fit, they are loaded one after the other instead: the same numbers, a little more slowly."""

    def __init__(self):
        super().__init__()
        self.deltas = [{}, {}]
        try:
            self.both = [self._load(0), self._load(1)]
        except wgpu.GPUError:
            self.both = None
        if not self.both:   # outside the except block, which would keep the failed load's memory in use
            gc.collect()
            self._load(1).release()   # the larger one alone must fit, or this card cannot do SDXL
            print(f"  {self.gpu.name}: not enough memory for both text encoders, so one at a time", flush=True)
        self.words = vocabulary(self.tok)

    def _load(self, i):
        if i == 0:
            return clip.TextEncoder(self.gpu, lib.SDXL / "text_encoder")
        return clip.TextEncoder(self.gpu, lib.SDXL / "text_encoder_2", heads=20, gelu="gelu")

    def encoders(self):
        """Each text encoder in turn, carrying the current LoRA's changes (self.deltas)."""
        for i in range(2):
            te = self.both[i] if self.both else self._load(i)
            te.patch(self.deltas[i])
            try:
                yield te
            finally:
                if not self.both:
                    te.release()

    def encode(self, prompts):
        """[N, 2048] at the last word and at end-of-text, from each encoder's next-to-last layer."""
        last, end = np.zeros((2, len(prompts), 2048), dtype=np.float32)
        offset = 0
        for te in self.encoders():
            width = te.width
            for part, ids in self._by_length(prompts):
                skip, _ = te(ids, stop=te.layers - 2, normalize=False)
                last[part, offset:offset + width] = skip[:, -2]
                end[part, offset:offset + width] = skip[:, -1]
            offset += width
        return last, end

    def templated(self, words):
        """{template: (last, end)}. All templates go through together, so an encoder is loaded only once."""
        last, end = self.encode([t.format(w) for t in TEMPLATES for w in words])
        n = len(words)
        return {t: (last[i * n:(i + 1) * n], end[i * n:(i + 1) * n]) for i, t in enumerate(TEMPLATES)}

    def states_of(self, words):
        """What base_states holds, for your own words or phrases."""
        return self.templated(words)

    def base_states(self):
        cache = lib.OUT / "sdxl_base.npz"
        if cache.exists():
            data = np.load(cache)
            return {t: (data[f"last{i}"], data[f"end{i}"]) for i, t in enumerate(TEMPLATES)}
        out, store = {}, {}
        for i, template in enumerate(TEMPLATES):
            out[template] = self.encode([template.format(w) for w in self.words])
            store[f"last{i}"], store[f"end{i}"] = out[template]
            print(f"  without a LoRA: {i + 1} of {len(TEMPLATES)}", flush=True)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache, **store)
        return out

    def scan(self, path, words=None, bases=None):
        if words is None:
            words, bases = self.words, self.base_states()
        gpu, bases = self.gpu, bases or self.states_of(words)
        self.deltas = [clip.lora_deltas(path, prefix) for prefix in ("lora_te1_", "lora_te2_")]
        changed = any(self.deltas)
        tuned = {t: end for t, (_, end) in self.templated(words).items()} if changed else None
        self.deltas = [{}, {}]
        keys, values = cross_attention(lib.SDXL / "unet" / "diffusion_pytorch_model.fp16.safetensors",
                                       path, diffusers_name)

        directions = [top_directions(vd, 2048) for _, vd in values]
        chunks = [slice(c, c + CHUNK) for c in range(0, len(words), CHUNK)]
        product = {t: [None] * len(chunks) for t in TEMPLATES}
        svd = {t: [0] * len(chunks) for t in TEMPLATES}
        full = {t: [0] * len(chunks) for t in TEMPLATES}

        # one batch of words and one layer at a time: all of them at once do not fit on an 8 GB card
        for i, cut in enumerate(chunks):
            states = {}
            for t in TEMPLATES:
                hb, eb = bases[t][0][cut], bases[t][1][cut]
                el = tuned[t][cut] if tuned else eb
                states[t] = (gpu.matrix(hb), gpu.matrix(eb), gpu.matrix(el),
                             gpu.matrix(eb / np.linalg.norm(eb, axis=1, keepdims=True)))
                product[t][i] = []
            for (_, kd), (w, vd), top in zip(keys, values, directions):
                kd, vd, w_after, w, top = (gpu.matrix(x) for x in (kd.T, vd.T, (w + vd).T, w.T, top))
                for t, (hb, eb, el, unit) in states.items():
                    product[t][i].append(gpu.norms(gpu.matmul(hb, kd)) * gpu.norms(gpu.matmul(hb, vd)))
                    two = gpu.read(gpu.matmul(unit, top))[:, :2]
                    svd[t][i] = svd[t][i] + (two ** 2).prod(axis=1)
                    before = gpu.matmul(eb, w)
                    full[t][i] = full[t][i] + gpu.norms(gpu.matmul(el, w_after), before) / gpu.norms(before)

        per_template = {}
        for t in TEMPLATES:
            eb = bases[t][1]
            el = tuned[t] if tuned else eb
            found = [("te_shift_end", np.linalg.norm(el - eb, axis=1))]
            if keys:
                found += [("unet_tokenscanner", np.concatenate([lower_median(np.stack(p)) for p in product[t]])),
                          ("unet_svd_end", np.concatenate(svd[t]) / len(keys)),
                          ("full_end", np.concatenate(full[t]) / len(values))]
            for name, value in found:
                per_template.setdefault(name, []).append(value)
        return {name: lower_median(np.stack(v)).tolist() for name, v in per_template.items()}
