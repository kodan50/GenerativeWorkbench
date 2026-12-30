"""
LoRA weight structure (header only) and optional statistics (needs NumPy).

Statistics describe the size of the change each module makes. They do not
say which words cause it.
"""

import math
import os
import re
from collections import Counter, defaultdict
from statistics import median

# suffix -> role
_ROLES = {
    ".lora_down.weight": "down", ".lora_up.weight": "up",
    ".lora_A.weight": "down", ".lora_B.weight": "up",
    ".lora_A.default.weight": "down", ".lora_B.default.weight": "up",
    ".lora.down.weight": "down", ".lora.up.weight": "up",
    "_lora.down.weight": "down", "_lora.up.weight": "up",
    ".lora_mid.weight": "mid", ".alpha": "alpha", ".dora_scale": "dora",
    ".diff": "diff", ".diff_b": "diff_b",
    ".hada_w1_a": "hada_w1_a", ".hada_w1_b": "hada_w1_b",
    ".hada_w2_a": "hada_w2_a", ".hada_w2_b": "hada_w2_b",
    ".hada_t1": "hada_t1", ".hada_t2": "hada_t2",
    ".lokr_w1": "lokr_w1", ".lokr_w2": "lokr_w2",
    ".lokr_w1_a": "lokr_w1_a", ".lokr_w1_b": "lokr_w1_b",
    ".lokr_w2_a": "lokr_w2_a", ".lokr_w2_b": "lokr_w2_b",
    ".lokr_t2": "lokr_t2",
}

COMPONENTS = {
    "te1": "Text encoder", "te2": "Text encoder 2",
    "unet": "UNet", "diffusion": "Diffusion transformer", "other": "Other",
}


def group_modules(tensors):
    """{module name: {role: tensor name}} and the names not recognised."""
    modules, unknown = defaultdict(dict), []
    for name in tensors:
        for suffix, role in _ROLES.items():
            if name.endswith(suffix):
                modules[name[:-len(suffix)]][role] = name
                break
        else:
            unknown.append(name)
    return dict(modules), unknown


def component_of(module):
    if module.startswith(("lora_te2_", "text_encoder_2.")):
        return "te2"
    if module.startswith(("lora_te_", "lora_te1_", "text_encoder.")):
        return "te1"
    if module.startswith(("lora_unet_", "unet.")):
        # Kohya also uses the lora_unet_ prefix for transformer models.
        if re.match(r"lora_unet_(double_blocks|single_blocks|blocks)_", module):
            return "diffusion"
        return "unet"
    if module.startswith(("diffusion_model.", "transformer.",
                          "lora_transformer")):
        return "diffusion"
    return "other"


def kind_of(module):
    flat = module.replace(".", "_")
    for kind, pattern in (
            ("cross-attention", r"attn2|cross_attn"),
            ("self-attention", r"attn1|self_attn|(?<![a-z])attn(?!2)|attention_"),
            ("feed-forward", r"_ff_|_mlp_|_ffn_|feed_forward"),
            ("attention projection", r"proj_(in|out)"),
            ("convolution/resnet", r"resnets|conv|_(in|out|emb)_layers|sampler"),
    ):
        # "attentions_0" is a UNet container, not an attention matrix.
        if re.search(pattern, flat.replace("attentions_", "")):
            return kind
    return "other"


def block_of(module):
    flat = module.replace(".", "_")
    if component_of(module) in ("te1", "te2"):
        match = re.search(r"layers_(\d+)", flat)
        return f"layer {int(match[1]):02d}" if match else "other"
    # Checked first: mid-block transformers also contain "blocks_<n>".
    if re.search(r"mid(dle)?_block", flat):
        return "mid"
    for pattern, label in ((r"down_blocks_(\d+)", "down {}"),
                           (r"up_blocks_(\d+)", "up {}"),
                           (r"input_blocks_(\d+)", "input {:>2}"),
                           (r"output_blocks_(\d+)", "output {:>2}"),
                           (r"(?:double_blocks)_(\d+)", "double {:02d}"),
                           (r"(?:single_(?:transformer_)?blocks)_(\d+)",
                            "single {:02d}"),
                           (r"(?:blocks|layers)_(\d+)", "block {:02d}")):
        match = re.search(pattern, flat)
        if match:
            return label.format(int(match[1]))
    return "other"


def _structure(name, roles, tensors):
    shape = {role: tensors[t]["shape"] for role, t in roles.items()}
    module = {"name": name, "component": component_of(name),
              "kind": kind_of(name), "block": block_of(name),
              "algorithm": "unknown", "rank": None, "alpha": None,
              "in": None, "out": None, "dora": "dora" in roles}
    if "down" in shape and "up" in shape:
        module.update(algorithm="lora", rank=shape["down"][0],
                      out=shape["up"][0], **{"in": math.prod(shape["down"][1:])})
    elif "hada_w1_a" in shape and "hada_w1_b" in shape:
        module.update(algorithm="loha", rank=shape["hada_w1_b"][0])
    elif any(r.startswith("lokr_") for r in shape):
        ranks = [shape[r][0] for r in ("lokr_w1_b", "lokr_w2_b") if r in shape]
        module.update(algorithm="lokr", rank=ranks[-1] if ranks else None)
    elif "diff" in shape or "diff_b" in shape:
        module["algorithm"] = "diff" if "diff" in shape else "bias diff"
    return module


class _Loader:
    """Reads single tensors by seeking, so the file is never held in memory."""

    def __init__(self, np, handle, tensors, offset):
        self.np, self.handle = np, handle
        self.tensors, self.offset = tensors, offset

    def __call__(self, name):
        np, info = self.np, self.tensors[name]
        start, end = info["data_offsets"]
        self.handle.seek(self.offset + start)
        raw = self.handle.read(end - start)
        if len(raw) != end - start:
            raise ValueError("Truncated tensor data")
        dtype = info["dtype"]
        if dtype == "BF16":
            wide = np.frombuffer(raw, "<u2").astype("<u4") << 16
            data = wide.view("<f4")
        else:
            types = {"F64": "<f8", "F32": "<f4", "F16": "<f2", "I64": "<i8",
                     "I32": "<i4"}
            if dtype not in types:
                raise ValueError(f"Unsupported dtype {dtype}")
            data = np.frombuffer(raw, types[dtype])
        return data.astype("float64").reshape(info["shape"])


def _product_stats(np, up, down):
    """Frobenius norm and effective rank of up @ down, without forming it."""
    up = up.reshape(up.shape[0], -1)
    down = down.reshape(down.shape[0], -1)
    gram = (up.T @ up) @ (down @ down.T)      # rank x rank
    energy = float(np.trace(gram))            # sum of s^2
    fourth = float(np.sum(gram * gram.T))     # sum of s^4
    if not energy > 0:
        return math.sqrt(max(energy, 0.0)) if energy == energy else energy, 0.0
    return math.sqrt(energy), energy * energy / fourth


def _statistics(np, module, roles, load):
    """Add norm, rms and effective_rank to a module, where well defined."""
    effective = None
    if "alpha" in roles:
        module["alpha"] = float(load(roles["alpha"]).reshape(-1)[0])
    rank, alpha = module["rank"], module["alpha"]
    scale = alpha / rank if alpha is not None and rank else 1.0

    if module["algorithm"] == "lora" and "mid" not in roles:
        norm, effective = _product_stats(
            np, load(roles["up"]), load(roles["down"]))
        norm *= abs(scale)
        elements = module["out"] * module["in"]
    elif module["algorithm"] in ("diff", "bias diff"):
        delta = load(roles.get("diff") or roles["diff_b"])
        norm, elements = float(np.linalg.norm(delta)), delta.size
    elif module["algorithm"] == "lokr" and "lokr_t2" not in roles:
        factors = []
        for w in ("lokr_w1", "lokr_w2"):
            if w in roles:
                factors.append(load(roles[w]))
            else:
                a, b = load(roles[w + "_a"]), load(roles[w + "_b"])
                factors.append(a @ b.reshape(b.shape[0], -1))
        # Alpha only applies when a factor is stored decomposed.
        if "lokr_w1" in roles and "lokr_w2" in roles:
            scale = 1.0
        # The norm of a Kronecker product is the product of the norms.
        norm = abs(scale) * math.prod(float(np.linalg.norm(f)) for f in factors)
        elements = math.prod(f.size for f in factors)
    else:
        return
    if not math.isfinite(norm):
        module["non_finite"] = True
        return
    module.update(norm=norm, rms=norm / math.sqrt(elements) if elements else 0.0,
                  effective_rank=effective)


def analyze(path, tensors, offset, stats=False):
    """Structure of every module; statistics too when stats is true."""
    names, unknown = group_modules(tensors)
    modules = [_structure(n, r, tensors) for n, r in sorted(names.items())]
    warnings = []

    if stats:
        # These matrices are small: BLAS threading mostly adds overhead.
        # Set the variables yourself to override.
        for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS",
                     "MKL_NUM_THREADS"):
            os.environ.setdefault(name, "1")
        try:
            import numpy as np
        except ImportError:
            warnings.append("Weight statistics need NumPy (pip install numpy).")
            stats = False
    if stats:
        with open(path, "rb") as handle:
            load = _Loader(np, handle, tensors, offset)
            for module in modules:
                try:
                    _statistics(np, module, names[module["name"]], load)
                except Exception as exc:  # report, and carry on
                    module["error"] = str(exc)
    return {"modules": modules, "summary": summarize(modules, stats),
            "unrecognised_tensors": unknown, "has_statistics": stats,
            "warnings": warnings + _warnings(modules, unknown, stats)}


def _group(modules, key):
    groups = defaultdict(list)
    for m in modules:
        groups[key(m)].append(m)
    result = {}
    for name, items in sorted(groups.items()):
        rms = [m["rms"] for m in items if "rms" in m]
        entry = {"modules": len(items),
                 "median_rms": median(rms) if rms else None,
                 "max_rms": max(rms) if rms else None}
        result[name] = entry
    return result


def summarize(modules, stats):
    components = {}
    for component in COMPONENTS:
        items = [m for m in modules if m["component"] == component]
        if not items:
            continue
        effective = [m["effective_rank"] for m in items
                     if m.get("effective_rank")]
        components[component] = {
            **_group(items, lambda m: component)[component],
            "ranks": dict(Counter(m["rank"] for m in items if m["rank"])),
            "alphas": dict(Counter(f"{m['alpha']:g}" for m in items
                                   if m["alpha"] is not None)),
            "median_effective_rank": median(effective) if effective else None,
            "by_kind": _group(items, lambda m: m["kind"]),
            "by_block": _group(items, lambda m: m["block"]),
        }
    ranked = sorted((m for m in modules
                     if "rms" in m and m["algorithm"] != "bias diff"),
                    key=lambda m: m["rms"], reverse=True)
    return {
        "algorithms": dict(Counter(m["algorithm"] for m in modules)),
        "has_text_encoder": any(c in components for c in ("te1", "te2")),
        "components": components,
        "largest": [{"name": m["name"], "rms": m["rms"]} for m in ranked[:8]]
        if stats else [],
    }


def _warnings(modules, unknown, stats):
    notes = []

    def count(condition, text):
        n = sum(map(condition, modules))
        if n:
            notes.append(f"{n} module(s) {text}")

    count(lambda m: m["algorithm"] == "unknown", "have an incomplete or unknown layout.")
    count(lambda m: m["dora"], "use DoRA; norms exclude its rescaling.")
    if unknown:
        notes.append(f"{len(unknown)} tensor(s) not recognised.")
    if stats:
        count(lambda m: "error" in m, "could not be read.")
        count(lambda m: m.get("non_finite", False), "contain NaN or infinity.")
        count(lambda m: m.get("norm") == 0, "make no change (all zero).")
        count(lambda m: "norm" not in m and "error" not in m
              and not m.get("non_finite"), "have no statistics (layout not supported).")
    return notes
