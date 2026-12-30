"""Compare phrases using a base checkpoint's token embedding table."""

import math
from itertools import combinations

from .safetensors_reader import read_header, read_rows


def compare(base_model, analysis):
    """
    Cosine similarity of mean token embeddings, per text encoder.

    These are the input embeddings only: no transformer layers are run and no
    LoRA is applied.
    """
    _, tensors, offset = read_header(base_model)
    names = [n for n in tensors if n.endswith("token_embedding.weight")]
    if not names:
        raise ValueError("No token embedding table found in base model")

    items = analysis["phrases"]
    ids = sorted({t["id"] for item in items for t in item["tokens"]})
    results = []
    for name in sorted(names):
        rows = read_rows(base_model, tensors[name], offset, ids)
        vectors = {
            item["phrase"]: [
                sum(column) / len(item["tokens"])
                for column in zip(*(rows[t["id"]] for t in item["tokens"]))]
            for item in items if item["tokens"]}
        results.append({
            "tensor": name,
            "width": tensors[name]["shape"][1],
            "similarities": [
                {"phrases": [a, b], "cosine": _cosine(vectors[a], vectors[b])}
                for a, b in combinations(vectors, 2)],
        })
    return results


def _cosine(a, b):
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0
