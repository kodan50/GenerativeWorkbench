"""
Rank words by how far a LoRA moves the SD1.x text encoder's output for them.

Needs NumPy. A high score means training changed how the word is read. It does
not show that the word activates anything, or what it does to an image.
"""

import hashlib
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

from .safetensors_reader import read_header
from .weight_analysis import _Loader, component_of, group_modules

START, END = 49406, 49407
BATCH = 256
_BASE_PREFIXES = ("cond_stage_model.transformer.text_model.", "text_model.")


def _numpy():
    try:
        import numpy
    except ImportError:
        raise ValueError("--sweep needs NumPy (pip install numpy)") from None
    return numpy


def load_base(path):
    """CLIP-L text encoder weights from an SD1.x checkpoint or CLIP file."""
    np = _numpy()
    _, tensors, offset = read_header(path)
    if any(n.startswith("conditioner.") for n in tensors):
        raise ValueError("--sweep supports SD1.x base models only")
    for prefix in _BASE_PREFIXES:
        if prefix + "embeddings.token_embedding.weight" in tensors:
            break
    else:
        raise ValueError("No SD1.x CLIP text encoder in base model")
    with open(path, "rb") as handle:
        load = _Loader(np, handle, tensors, offset)
        weights = {n[len(prefix):]: load(n).astype("float32")
                   for n in tensors
                   if n.startswith(prefix) and not n.endswith("position_ids")}
    if weights["embeddings.token_embedding.weight"].shape[1] != 768:
        raise ValueError("--sweep supports SD1.x base models only")
    return weights


def apply_lora(base, path):
    """Copy of the base weights with the LoRA's text encoder changes added."""
    np = _numpy()
    _, tensors, offset = read_header(path)
    modules, _ = group_modules(tensors)
    wanted = {n: r for n, r in modules.items() if component_of(n) == "te1"}
    if not wanted:
        raise ValueError("This LoRA has no text encoder weights to sweep")
    if any(n.startswith("lora_te2_") for n in tensors):
        raise ValueError("--sweep does not support SDXL LoRAs")

    targets = {k[:-len(".weight")].replace(".", "_"): k for k in base
               if k.startswith("encoder.") and k.endswith(".weight")}
    result = dict(base)
    with open(path, "rb") as handle:
        load = _Loader(np, handle, tensors, offset)
        for name, roles in wanted.items():
            flat = name.replace(".", "_")
            key = targets.get(flat[flat.find("encoder_layers_"):])
            if key is None or "down" not in roles or "up" not in roles \
                    or "mid" in roles or "dora" in roles:
                raise ValueError(f"Unsupported text encoder module: {name}")
            up, down = load(roles["up"]), load(roles["down"])
            scale = (float(load(roles["alpha"]).reshape(-1)[0]) / down.shape[0]
                     if "alpha" in roles else 1.0)
            result[key] = base[key] + (scale * (up @ down)).astype("float32")
    return result


def encode(weights, ids, skip=2):
    """
    Hidden states for a (batch, length) array of token ids.

    The attention mask is causal, so padding after a phrase cannot change its
    positions and is left out.
    """
    np = _numpy()
    batch, length = ids.shape
    x = (weights["embeddings.token_embedding.weight"][ids]
         + weights["embeddings.position_embedding.weight"][:length])
    width = x.shape[-1]
    heads = width // 64
    mask = np.triu(np.full((length, length), -1e9, "float32"), 1)

    def linear(v, key):
        out = (v.reshape(-1, v.shape[-1]) @ weights[key + ".weight"].T
               + weights[key + ".bias"])
        return out.reshape(batch, length, -1)

    def norm(v, key):
        centred = v - v.mean(-1, keepdims=True)
        variance = (centred ** 2).mean(-1, keepdims=True)
        return (centred / np.sqrt(variance + 1e-5) * weights[key + ".weight"]
                + weights[key + ".bias"])

    layers = 0
    while f"encoder.layers.{layers}.mlp.fc1.weight" in weights:
        layers += 1
    for i in range(layers - (skip - 1)):
        p = f"encoder.layers.{i}."
        h = norm(x, p + "layer_norm1")
        q, k, v = (linear(h, p + f"self_attn.{n}_proj")
                   .reshape(batch, length, heads, 64).transpose(0, 2, 1, 3)
                   for n in "qkv")
        a = q @ k.transpose(0, 1, 3, 2) / 8.0 + mask
        a = np.exp(a - a.max(-1, keepdims=True))
        a /= a.sum(-1, keepdims=True)
        x = x + linear((a @ v).transpose(0, 2, 1, 3).reshape(
            batch, length, width), p + "self_attn.out_proj")
        h = linear(norm(x, p + "layer_norm2"), p + "mlp.fc1")
        h = h / (1 + np.exp(np.float32(-1.702) * h))
        x = x + linear(h, p + "mlp.fc2")
    return norm(x, "final_layer_norm")


def vocabulary(tokenizer):
    """[(word, [token id])] for alphabetic words that are a single token."""
    words = []
    for token, ident in tokenizer.vocab.items():
        word = token[:-len("</w>")]
        if (token.endswith("</w>") and len(word) > 1 and word.isascii()
                and word.isalpha()
                and [t["id"] for t in tokenizer.tokenize(word)] == [ident]):
            words.append((word, [ident]))
    return sorted(words)


def _batches(phrases):
    """Indices grouped by token length, so no padding is needed."""
    groups = defaultdict(list)
    for index, (_, ids) in enumerate(phrases):
        groups[len(ids)].append(index)
    for indices in groups.values():
        for start in range(0, len(indices), BATCH):
            yield indices[start:start + BATCH]


def _run(weights, phrases, indices, skip):
    np = _numpy()
    ids = np.array([[START, *phrases[i][1]] for i in indices])
    return encode(weights, ids, skip)[:, 1:]


def _progress(label, done, total, started):
    left = (time.time() - started) / done * (total - done)
    print(f"\r  {label}: {done}/{total}, about {left / 60:.0f} min left ",
          end="" if done < total else "\n", file=sys.stderr, flush=True)


def base_outputs(base_path, base, phrases, skip, cache_dir=None):
    """Outputs without any LoRA, cached on disk for the next run."""
    np = _numpy()
    stat = os.stat(base_path)
    key = repr((str(Path(base_path).resolve()), stat.st_size, stat.st_mtime_ns,
                skip, phrases))
    cache_dir = Path(cache_dir or Path.home() / ".cache/lorainspect/base")
    cache = cache_dir / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".npz")
    try:
        with np.load(cache, allow_pickle=False) as data:
            return {int(k): data[k] for k in data.files}
    except (OSError, ValueError):
        pass

    result, done, started = {}, 0, time.time()
    for indices in _batches(phrases):
        for i, out in zip(indices, _run(base, phrases, indices, skip)):
            result[i] = out.copy()
        done += len(indices)
        _progress("without LoRA", done, len(phrases), started)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        np.savez(cache, **{str(i): v for i, v in result.items()})
    except OSError as exc:
        print(f"  Could not cache base outputs: {exc}", file=sys.stderr)
    return result


def score(plain, lora, phrases, skip):
    """Mean relative change per phrase over its own token positions."""
    np = _numpy()
    scores, done, started = [0.0] * len(phrases), 0, time.time()
    for indices in _batches(phrases):
        changed = _run(lora, phrases, indices, skip)
        for i, out in zip(indices, changed):
            scores[i] = float(np.mean(
                np.linalg.norm(out - plain[i], axis=-1)
                / np.linalg.norm(plain[i], axis=-1)))
        done += len(indices)
        _progress("with LoRA", done, len(phrases), started)
    return scores


def sweep(lora_path, base_path, tokenizer, known=(), extra=(), skip=2,
          cache_dir=None):
    """Rank the vocabulary plus extra phrases; place known phrases in it."""
    base = load_base(base_path)
    lora = apply_lora(base, lora_path)  # fail before the slow part

    phrases = vocabulary(tokenizer)
    pool = len(phrases)
    seen = {word for word, _ in phrases}
    for phrase in [*extra, *known]:
        ids = [t["id"] for t in tokenizer.tokenize(phrase)]
        if phrase not in seen and 0 < len(ids) <= 75:
            seen.add(phrase)
            phrases.append((phrase, ids))

    plain = base_outputs(base_path, base, phrases, skip, cache_dir)
    scores = score(plain, lora, phrases, skip)
    ranked = sorted(zip((p for p, _ in phrases), scores),
                    key=lambda item: item[1], reverse=True)
    position = {phrase: n for n, (phrase, _) in enumerate(ranked, 1)}
    value = dict(ranked)
    return {
        "base_model": str(base_path), "clip_skip": skip,
        "vocabulary_words": pool, "ranked_phrases": len(ranked),
        "median_score": ranked[len(ranked) // 2][1],
        "known": [{"phrase": p, "rank": position[p], "score": value[p]}
                  for p in known if p in position],
        "ranking": [{"phrase": p, "score": s} for p, s in ranked],
    }
