#!/usr/bin/env python3
"""Say what kind of model a .safetensors file is, and which folder it goes in.

    ./modeltype.py FILE_OR_FOLDER...
    ./modeltype.py -v FILE          # also show metadata and key names

Only the file's header (tensor names, shapes, types) is read. Nothing is loaded,
run, moved or changed. The answer comes from naming patterns, so a new or unusual
model may be reported as unknown, or matched to a related family.
"""
import json
import os
import re
import struct
import sys
from collections import Counter

MAX_HEADER = 100 * 1024 * 1024


def read_header(path):
    """Return (tensors, metadata). Raise ValueError if this is not safetensors."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        raw = f.read(8)
        if len(raw) < 8:
            raise ValueError("too short to be a safetensors file")
        length = struct.unpack("<Q", raw)[0]
        if length > min(size - 8, MAX_HEADER):
            raise ValueError("not a safetensors file, or the download is incomplete")
        header = json.loads(f.read(length))
    if not isinstance(header, dict):
        raise ValueError("header is not a table of tensors")
    meta = header.pop("__metadata__", None)
    meta = meta if isinstance(meta, dict) else {}
    if not header:
        raise ValueError("contains no tensors")
    end = 0
    for info in header.values():
        try:
            end = max(end, int(info["data_offsets"][1]))
            info["shape"], info["dtype"] = list(info["shape"]), str(info["dtype"])
        except (KeyError, TypeError, IndexError):
            raise ValueError("header has a malformed tensor entry")
    if 8 + length + end > size:
        raise ValueError("file is truncated: download it again")
    return header, meta


class Keys:
    def __init__(self, tensors):
        self.t = tensors
        self.text = "\n".join(tensors)

    def has(self, pattern):
        return re.search(pattern, self.text, re.M) is not None

    def dim(self, pattern, axis):
        """Size along one axis of the first matching tensor, or None."""
        for name, info in self.t.items():
            if re.search(pattern, name) and len(info["shape"]) > abs(axis) - (axis < 0):
                return info["shape"][axis]
        return None


# Width of the text features the U-Net attends to.
UNET_WIDTH = {768: "SD 1.5", 1024: "SD 2.x", 2048: "SDXL", 1280: "SDXL refiner"}


def diffusion_family(k):
    """Family of an image/video model, from its block names. None if unrecognised."""
    if k.has(r"(input_blocks|down_blocks)[._]\d"):
        width = k.dim(r"attn2[._]to_k(\.lora_(down|A))?\.weight$", 1)
        if width in UNET_WIDTH:
            return UNET_WIDTH[width]
    if k.has(r"audio_adaln_single|audio_embeddings_connector|av_ca_a2v|audio_prompt_adaln"):
        return "LTX-2"
    if k.has(r"proj[._]ffn_(up_gate|down)|final_linear_video|video_head_modulation|text_embedder[._]blocks"):
        return "MOSS-Image"
    if k.has(r"double_stream_modulation|to_qkv_mlp_proj"):
        return "FLUX.2"
    if k.has(r"distilled_guidance_layer"):
        return "Chroma"
    if k.has(r"txt_in[._]individual_token_refiner"):
        return "HunyuanVideo"
    if k.has(r"double_blocks[._]\d|single_transformer_blocks[._]\d+[._]"):
        # A full FLUX.2 model was caught above. FLUX add-ons often use the same
        # names for both generations, so do not guess which one.
        is_addon = k.has(r"lora|hada_w|lokr_w")
        return "FLUX (1 or 2)" if is_addon else "FLUX.1"
    if k.has(r"joint_blocks[._]\d"):
        return "SD 3.x"
    if k.has(r"transformer_blocks[._]\d+[._](img_mlp|txt_mlp|img_mod|txt_mod)"):
        return "Qwen-Image"
    if k.has(r"noise_refiner") or k.has(r"context_refiner"):
        width = k.dim(r"cap_embedder\.1\.weight$", 1)
        return {2560: "Z-Image", 2304: "Lumina 2"}.get(width, "Z-Image / Lumina 2 type")
    if k.has(r"adaln_modulation_cross_attn"):
        return "Anima" if k.has(r"llm_adapter") else "Cosmos Predict2"
    if k.has(r"blocks[._]\d+[._]cross_attn") and k.has(r"blocks[._]\d+[._]self_attn"):
        return "Wan (video)"
    if k.has(r"adaln_single") and k.has(r"caption_projection"):
        return "LTX-Video or PixArt type"
    # LoRAs often train only attention layers, so fall back to narrower hints.
    if k.has(r"layers[._]\d+[._]adaLN_modulation") and k.dim(r"attention[._]to_k\.lora_(A|down)\.weight$", 1) == 3840:
        return "Z-Image"
    if k.has(r"transformer_blocks[._]\d+[._]attn[._]add_[kqv]_proj"):
        return "FLUX or Qwen-Image type"
    return None


def lora_folder(family):
    """Subfolder names this project already uses under models/loras/."""
    known = {"SD 1.5": "sd15", "SDXL": "sdxl", "Z-Image": "z-image", "FLUX.2": "flux2-klein",
             "LTX-2": "ltx2", "MOSS-Image": "moss-image"}
    return "loras/" + known[family] if family in known else "loras"


def metadata_hint(meta):
    for key in ("modelspec.architecture", "ss_base_model_version", "ss_sd_model_name",
                "base_model", "model_version"):
        if meta.get(key):
            return f"{key} = {clean(meta[key])}"
    return None


def classify(tensors, meta):
    """Return (kind, folder under models/ or None, list of notes)."""
    k = Keys(tensors)
    notes = []

    # --- add-ons first: their names contain the names of the model they modify
    if k.has(r"[._](lora_down|lora_up|lora_A|lora_B|hada_w1_a|hada_w1|lokr_w1|lokr_w1_a|lokr_w2|lora\.down|lora\.up)([._]|$)"):
        if k.has(r"hada_w1"):
            kind = "LoHa"
        elif k.has(r"lokr_w"):
            kind = "LoKr"
        else:
            kind = "LoRA"
        family = diffusion_family(k)
        if k.has(r"^lora_te2_"):
            family = "SDXL"
        if family is None:
            width = k.dim(r"attn2_to_k\.lora_down\.weight$", 1)
            family = UNET_WIDTH.get(width)
        if family is None:
            notes.append("Base model family not recognised: check the download page.")
        else:
            notes.append(f"Only works with {family} models.")
        return f"{kind} for {family or 'unknown family'}", lora_folder(family), notes

    if k.has(r"^(control_model\.|input_hint_block|controlnet_|control_blocks|control_layers)|\.input_hint_block\."):
        return "ControlNet", "controlnet", notes
    if k.has(r"^(ip_adapter\.|image_proj\.)"):
        return "IP-Adapter", "ipadapter", notes
    if k.has(r"^(emb_params|string_to_param.*)$") or set(tensors) <= {"clip_l", "clip_g"}:
        return "Textual inversion embedding", "embeddings", notes

    # --- LTX-2 parts that are not the main model
    config = meta.get("config", "")
    if k.has(r"^duration_head\."):
        return "LTX-2 duration head (model patch)", "model_patches", notes
    if k.has(r"^post_upsample_res_blocks\.") and k.has(r"^final_conv\."):
        if '"temporal_upsample": true' in config:
            kind = "temporal"
        elif '"spatial_upsample": true' in config:
            kind = "spatial"
        else:
            kind = "spatial or temporal"
        notes.append("Part of an LTX-2 pipeline; the file name or its page says which version.")
        return f"LTX-2 latent upscaler ({kind})", "latent_upscale_models", notes
    if k.has(r"^audio_vae\.") and k.has(r"^vocoder\."):
        return "Audio VAE and vocoder (LTX-2)", "vae", notes
    if k.has(r"^decoder\.(det_stages|diff_blocks)") or "CausalVideoAutoencoder" in config \
            or "CausalDiffusionVAE" in config:
        return "VAE, LTX-2 video", "vae", notes

    # --- full checkpoints and bare diffusion models
    has_vae = k.has(r"^(first_stage_model|vae)\.")
    has_te = k.has(r"^(cond_stage_model|conditioner|text_encoders)\.")
    family = diffusion_family(k)
    if family or k.has(r"^model\.diffusion_model\."):
        name = family or "unknown family"
        if has_vae and has_te:
            return f"Full checkpoint, {name} (model + text encoder + VAE)", "checkpoints", notes
        if has_vae or has_te:
            missing = "VAE" if has_te else "text encoder"
            notes.append(f"No {missing} inside: load that separately.")
            return f"Partial checkpoint, {name}", "checkpoints", notes
        notes.append("Needs a separate text encoder and VAE.")
        if k.has(r"(^|\.)down_blocks\.\d"):
            notes.append("Diffusers layout: some programs need the whole repository folder.")
        return f"Diffusion model only, {name}", "diffusion_models", notes

    # --- upscalers
    if k.has(r"^(model\.1\.sub\.|body\.\d+\.rdb|conv_first\.|layers\.\d+\.residual_group)"):
        return "Upscaler (ESRGAN / SwinIR type)", "upscale_models", notes

    # --- VAEs
    if k.has(r"^(first_stage_model\.|vae\.)?decoder\.(conv_in|conv1|up\.|up_blocks|upsamples|middle|mid)"):
        channels = k.dim(r"decoder\.(conv_in|conv1)(\.conv)?\.weight$", 1)
        family = {4: "SD 1.5 / SDXL type", 16: "16-channel (FLUX.1, SD 3, Qwen-Image or Wan type)",
                  32: "32-channel (FLUX.2 type)", 48: "48-channel (Wan 2.2 type)"}.get(channels)
        if k.has(r"decoder\.upsamples") and channels == 16:
            family = "Qwen-Image / Wan 2.1 type"
        if channels in (4, 16):
            notes.append("Families sharing this shape are not interchangeable: trust the file name or source.")
        return f"VAE, {family or 'unknown family'}", "vae", notes

    # --- text and vision encoders
    if k.has(r"(^|\.)vision_model\.encoder\.layers\.") and not k.has(r"(^|\.)language_model\."):
        return "CLIP vision / image encoder", "clip_vision", notes
    if k.has(r"(^|\.)text_model\.encoder\.layers\.|^transformer\.resblocks\."):
        width = k.dim(r"token_embedding(\.weight)?$", 1)
        name = {768: "CLIP-L", 1024: "OpenCLIP-H", 1280: "CLIP-G"}.get(width, "CLIP")
        return f"Text encoder, {name}", "text_encoders", notes
    if k.has(r"(^|\.)encoder\.block\.\d+\.layer\."):
        width = k.dim(r"(^|\.)shared\.weight$", 1)
        per_block = k.has(r"encoder\.block\.1\.layer\.0\.SelfAttention\.relative_attention_bias")
        name = "UMT5" if per_block else "T5"
        return f"Text encoder, {name}" + (" XXL" if width == 4096 else ""), "text_encoders", notes
    if k.has(r"(^|\.)layers\.\d+\.self_attn\.q_proj"):
        width = k.dim(r"embed_tokens\.weight$", 1)
        layers = {int(n) for n in re.findall(r"layers\.(\d+)\.self_attn\.q_proj\.weight", k.text)}
        notes.append("This is a language model. As an image text encoder it must match "
                     "exactly what the diffusion model expects.")
        return (f"Language model / text encoder ({len(layers)} layers, width {width})",
                "text_encoders", notes)

    return "Unknown", None, ["No pattern matched. Run with -v and check the download page."]


def clean(value, limit=100):
    """Make text from a file safe to print."""
    text = "".join(c if c.isprintable() else "?" for c in str(value))
    return text if len(text) <= limit else text[:limit] + "..."


def report(path, verbose):
    print(clean(path, 1000))
    try:
        tensors, meta = read_header(path)
        kind, folder, notes = classify(tensors, meta)
    except (OSError, ValueError, TypeError, RecursionError) as e:
        print(f"  ERROR: {clean(e, 200)}\n")
        return False
    if re.search(r"-\d{5}-of-\d{5}\.safetensors$", path):
        notes.append("One part of a split model: the result describes this part only.")
    types = Counter(t["dtype"] for t in tensors.values())
    print(f"  Type:   {kind}")
    print(f"  Folder: {'models/' + folder + '/' if folder else '(not determined)'}")
    print(f"  Format: {', '.join(clean(d) for d, _ in types.most_common(3))}; "
          f"{len(tensors)} tensors; {os.path.getsize(path) / 1e9:.2f} GB")
    hint = metadata_hint(meta)
    if hint:
        print(f"  File says: {hint}")
    for note in notes:
        print(f"  Note:   {note}")
    if verbose:
        for key, value in meta.items():
            print(f"    meta {clean(key)}: {clean(value)}")
        for name in sorted(tensors)[:30]:
            print(f"    {clean(name)} {tensors[name]['shape']}")
    print()
    return True


def main(argv):
    verbose = "-v" in argv
    paths = [a for a in argv if a != "-v"]
    if not paths or any(a.startswith("-") for a in paths):
        print(__doc__.strip())
        return 0 if set(argv) & {"-h", "--help"} else 2
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                files += sorted(os.path.join(root, n) for n in names
                                if n.lower().endswith(".safetensors"))
        else:
            files.append(p)
    if not files:
        print("No .safetensors files found.")
        return 1
    results = [report(f, verbose) for f in files]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
