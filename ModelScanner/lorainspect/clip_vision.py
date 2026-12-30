"""CLIP ViT-L/14 image embeddings in NumPy (needs NumPy and Pillow)."""

from .safetensors_reader import read_header
from .weight_analysis import _Loader

SIZE, PATCH = 224, 14
_MEAN = (0.48145466, 0.4578275, 0.40821073)
_STD = (0.26862954, 0.26130258, 0.27577711)


def load(path):
    import numpy as np
    _, tensors, offset = read_header(path)
    if "visual_projection.weight" not in tensors:
        raise ValueError("Not a full CLIP model with a vision tower")
    with open(path, "rb") as handle:
        read = _Loader(np, handle, tensors, offset)
        return {n: read(n).astype("float32") for n in tensors
                if n.startswith(("vision_model.", "visual_projection."))
                and not n.endswith("position_ids")}


def preprocess(path):
    """Resize the shorter side to 224, centre crop and normalise."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("RGB")
        scale = SIZE / min(image.size)
        image = image.resize(
            (round(image.width * scale), round(image.height * scale)),
            Image.BICUBIC)
        left, top = (image.width - SIZE) // 2, (image.height - SIZE) // 2
        image = image.crop((left, top, left + SIZE, top + SIZE))
        pixels = np.asarray(image, dtype="float32") / 255.0
    pixels = (pixels - np.array(_MEAN, "float32")) / np.array(_STD, "float32")
    return pixels.transpose(2, 0, 1)


def embed(weights, pixels):
    """Unit-length image embedding for one preprocessed (3, 224, 224) image."""
    import numpy as np
    grid = SIZE // PATCH
    patches = (pixels.reshape(3, grid, PATCH, grid, PATCH)
               .transpose(1, 3, 0, 2, 4).reshape(grid * grid, -1))
    p = "vision_model."
    kernel = weights[p + "embeddings.patch_embedding.weight"]
    x = patches @ kernel.reshape(kernel.shape[0], -1).T
    x = np.vstack([weights[p + "embeddings.class_embedding"], x])
    x = x + weights[p + "embeddings.position_embedding.weight"]

    def norm(v, key):
        centred = v - v.mean(-1, keepdims=True)
        variance = (centred ** 2).mean(-1, keepdims=True)
        return (centred / np.sqrt(variance + 1e-5) * weights[key + ".weight"]
                + weights[key + ".bias"])

    def linear(v, key):
        return v @ weights[key + ".weight"].T + weights[key + ".bias"]

    x = norm(x, p + "pre_layrnorm")  # the spelling used in the model file
    length, width = x.shape
    heads, i = width // 64, 0
    while f"{p}encoder.layers.{i}.mlp.fc1.weight" in weights:
        q = f"{p}encoder.layers.{i}."
        h = norm(x, q + "layer_norm1")
        query, key, value = (
            linear(h, q + f"self_attn.{n}_proj")
            .reshape(length, heads, 64).transpose(1, 0, 2) for n in "qkv")
        a = query @ key.transpose(0, 2, 1) / 8.0
        a = np.exp(a - a.max(-1, keepdims=True))
        a /= a.sum(-1, keepdims=True)
        x = x + linear((a @ value).transpose(1, 0, 2).reshape(length, width),
                       q + "self_attn.out_proj")
        h = linear(norm(x, q + "layer_norm2"), q + "mlp.fc1")
        h = h / (1 + np.exp(np.float32(-1.702) * h))
        x = x + linear(h, q + "mlp.fc2")
        i += 1
    out = norm(x[0], p + "post_layernorm") @ weights["visual_projection.weight"].T
    return out / np.linalg.norm(out)
