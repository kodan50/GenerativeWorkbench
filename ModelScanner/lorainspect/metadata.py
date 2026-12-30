"""Metadata normalisation, file classification and training-tag parsing."""

import json
import re
from collections import Counter

DISPLAY_FIELDS = {
    "ss_output_name": "Output Name",
    "ss_base_model_version": "Base Model Version",
    "ss_sd_model_name": "Trained On",
    "ss_clip_skip": "Clip Skip",
    "ss_network_module": "Network Module",
    "ss_network_dim": "Network Dimension",
    "ss_network_alpha": "Network Alpha",
    "ss_learning_rate": "Learning Rate",
    "ss_num_train_images": "Training Images",
    "ss_num_epochs": "Epochs",
    "ss_steps": "Training Steps",
    "ss_training_comment": "Training Comment",
    "modelspec.title": "Model Title",
    "modelspec.description": "Description",
    "modelspec.author": "Author",
    "modelspec.architecture": "Architecture",
    "modelspec.implementation": "Implementation",
    "modelspec.date": "Date",
    "modelspec.license": "License",
    "modelspec.tags": "Model Tags",
}

_LORA_MARKERS = (".lora_down.", ".lora_up.", ".lora_A.", ".lora_B.",
                 ".lora.down.", ".lora.up.", ".hada_w1", ".lokr_w1",
                 ".lokr_w1_a")


# Kohya splits captions on "," only, so Chinese/Japanese commas stay in a tag.
COMMAS = re.compile("[,\uff0c\u3001]")


def value_of(metadata, key):
    """Metadata value, treating Kohya's literal 'None' as absent."""
    value = metadata.get(key)
    if value is None or str(value).strip() in ("", "None"):
        return None
    return value


def load_json(value):
    """Decode a JSON-encoded metadata string; return other values unchanged."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return value
    return value


def classify(tensors):
    """Classify a file from its tensor names: lora, checkpoint or other."""
    if any(marker in name for name in tensors for marker in _LORA_MARKERS):
        return "lora"
    if any(name.startswith(("model.diffusion_model.", "first_stage_model.",
                            "cond_stage_model.", "conditioner."))
           for name in tensors):
        return "checkpoint"
    return "other"


def detect_family(metadata, tensors):
    """Return (family, evidence). Family is None when it cannot be told."""
    for key in ("ss_base_model_version", "modelspec.architecture"):
        text = str(value_of(metadata, key) or "").lower()
        for needle, family in (("sdxl", "SDXL"), ("stable-diffusion-xl", "SDXL"),
                               ("flux", "Flux"), ("sd3", "SD3"), ("wan", "Wan"),
                               ("stable-diffusion-3", "SD3"),
                               ("sd_v1", "SD1.x"),
                               ("stable-diffusion-v1", "SD1.x"),
                               ("sd_v2", "SD2.x"),
                               ("stable-diffusion-v2", "SD2.x")):
            if needle in text:
                return family, f"metadata {key}={value_of(metadata, key)}"

    if any(n.startswith("lora_te2_") for n in tensors):
        return "SDXL", "has a second text encoder (lora_te2)"
    if any("double_blocks" in n or "single_transformer_blocks" in n
           for n in tensors):
        return "Flux", "tensor names contain Flux blocks"

    if any(n.startswith("diffusion_model.blocks.") and ".cross_attn." in n
           for n in tensors):
        return "Wan", "tensor names contain Wan-style blocks"

    # Layout guesses for transformer models.
    joined = "\n".join(tensors).lower()
    if "audio" in joined and "transformer_blocks" in joined:
        return "LTX-Video", "tensor names have audio transformer blocks (a guess)"
    if "img_mlp" in joined and "txt_mlp" in joined:
        return "Qwen-Image", "tensor names have img_mlp/txt_mlp (a guess)"
    if "adaln_modulation" in joined and "layers." in joined:
        return "Z-Image", "tensor names have layers/adaLN_modulation (a guess)"

    # Cross-attention keys take the text encoder width as their input.
    widths = {768: "SD1.x", 1024: "SD2.x", 2048: "SDXL"}
    for name, info in tensors.items():
        flat = name.replace(".", "_")
        if ("attn2_to_k_" in flat and len(info["shape"]) >= 2
                and any(m in name for m in ("lora_down", "lora_A", "lora.down"))):
            width = info["shape"][1]
            if width in widths:
                return widths[width], f"cross-attention input width {width}"
    return None, None


def checkpoint_family(tensors):
    """Family of a base checkpoint, from its text encoder tensor names."""
    if any(n.startswith("conditioner.embedders.1.") for n in tensors):
        return "SDXL"
    if any(n.startswith("cond_stage_model.transformer.") for n in tensors):
        return "SD1.x"
    if any(n.startswith("cond_stage_model.model.") for n in tensors):
        return "SD2.x"
    return None


def component_counts(tensors):
    """Count tensors for the text encoder(s) and the UNet/diffusion model."""
    counts = Counter()
    for name in tensors:
        if name.startswith(("lora_te", "text_encoder")):
            counts["text_encoder"] += 1
        elif name.startswith(("lora_unet", "unet.", "diffusion_model.",
                              "lora_transformer", "transformer.")):
            counts["unet"] += 1
        else:
            counts["other"] += 1
    return dict(counts)


def parse_tag_frequency(metadata):
    """Total tag counts over all datasets, ignoring surrounding spaces."""
    counter = Counter()
    for tags in _datasets(metadata).values():
        counter.update(tags)
    return counter


def _dataset_list(metadata):
    """The dicts in ss_datasets, which newer Kohya versions write."""
    raw = load_json(metadata.get("ss_datasets"))
    return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []


def _datasets(metadata):
    """{dataset folder name: Counter of tags}."""
    raw = load_json(metadata.get("ss_tag_frequency"))
    if not isinstance(raw, dict) or not raw:
        raw = {}
        for dataset in _dataset_list(metadata):
            tags = dataset.get("tag_frequency")
            if isinstance(tags, dict):
                for name, counts in tags.items():
                    if isinstance(counts, dict):
                        raw.setdefault(name, Counter()).update(
                            {t: c for t, c in counts.items()
                             if isinstance(c, (int, float))})
    result = {}
    if not isinstance(raw, dict):
        return result
    for name, tags in raw.items():
        if isinstance(tags, dict):
            counter = Counter()
            for tag, count in tags.items():
                if not isinstance(count, (int, float)):
                    continue
                parts = (p.strip() for p in COMMAS.split(str(tag)))
                # dict.fromkeys: count a repeated word once per caption tag.
                for part in dict.fromkeys(p for p in parts if p):
                    counter[part] += count
            result[str(name)] = counter
    return result


def datasets(metadata):
    """Per-dataset image counts and tags."""
    dirs = load_json(metadata.get("ss_dataset_dirs"))
    dirs = dirs if isinstance(dirs, dict) else {}
    if not dirs:
        for dataset in _dataset_list(metadata):
            subsets = dataset.get("subsets")
            for subset in subsets if isinstance(subsets, list) else []:
                if isinstance(subset, dict) and subset.get("image_dir"):
                    name = str(subset["image_dir"]).rstrip("/\\")
                    name = re.split(r"[/\\]", name)[-1]
                    dirs[name] = {"img_count": subset.get("img_count")}
    tags = _datasets(metadata)
    result = []
    for name in sorted(set(dirs) | set(tags)):
        info = dirs.get(name)
        images = info.get("img_count") if isinstance(info, dict) else None
        result.append({"name": name, "images": images,
                       "tags": tags.get(name, Counter())})
    return result
