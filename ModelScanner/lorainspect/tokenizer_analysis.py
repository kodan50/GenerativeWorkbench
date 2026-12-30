"""
CLIP BPE tokenisation and phrase comparison (standard library only).

Needs the vocab.json and merges.txt of a CLIP tokenizer. SD1.x, SD2.x and
both SDXL encoders use this vocabulary. T5 encoders (SD3, Flux) do not.
"""

import json
import os
import unicodedata
from functools import lru_cache
from itertools import combinations
from pathlib import Path

_CONTRACTIONS = ("'s", "'t", "'re", "'ve", "'m", "'ll", "'d")
_END = "</w>"


def _byte_symbols():
    """The reversible byte -> printable character table used by CLIP."""
    keep = [*range(33, 127), *range(161, 173), *range(174, 256)]
    table = {b: chr(b) for b in keep}
    extra = 0
    for b in range(256):
        if b not in table:
            table[b] = chr(256 + extra)
            extra += 1
    return table


def split_words(text):
    """Letter runs, single digits, punctuation runs and contractions."""
    text = unicodedata.normalize("NFC", text)
    text = " ".join(text.split()).lower()
    words, i = [], 0

    def kind(char):
        if char.isspace():
            return " "
        category = unicodedata.category(char)[0]
        return category if category in "LN" else "P"

    while i < len(text):
        contraction = next(
            (c for c in _CONTRACTIONS if text.startswith(c, i)), None)
        if contraction:
            words.append(contraction)
            i += len(contraction)
            continue
        current = kind(text[i])
        j = i + 1
        if current in "LP":
            while j < len(text) and kind(text[j]) == current:
                j += 1
        if current != " ":
            words.append(text[i:j])
        i = j
    return words


class ClipTokenizer:
    def __init__(self, directory):
        directory = Path(directory)
        self.directory = directory
        with open(directory / "vocab.json", encoding="utf-8") as f:
            self.vocab = json.load(f)
        lines = (directory / "merges.txt").read_text(encoding="utf-8").split("\n")
        pairs = [tuple(line.split()) for line in lines
                 if line and not line.startswith("#version")]
        self.ranks = {pair: rank for rank, pair in enumerate(pairs)}
        self.symbols = _byte_symbols()
        self._bpe = lru_cache(maxsize=4096)(self._merge)

    def _merge(self, word):
        parts = [self.symbols[b] for b in word.encode("utf-8")]
        parts[-1] += _END
        while len(parts) > 1:
            pairs = set(zip(parts, parts[1:]))
            best = min(pairs, key=lambda p: self.ranks.get(p, float("inf")))
            if best not in self.ranks:
                break
            merged, i = [], 0
            while i < len(parts):
                if tuple(parts[i:i + 2]) == best:
                    merged.append(parts[i] + parts[i + 1])
                    i += 2
                else:
                    merged.append(parts[i])
                    i += 1
            parts = merged
        return tuple(parts)

    def tokenize(self, phrase):
        """List of {id, token}; '</w>' marks the end of a word."""
        unknown = self.vocab.get("<|endoftext|>")
        return [{"id": self.vocab.get(token, unknown), "token": token}
                for word in split_words(phrase) for token in self._bpe(word)]


def find_tokenizer(explicit=None):
    """Directory holding vocab.json and merges.txt, or None."""
    def usable(path):
        return all((path / n).is_file() for n in ("vocab.json", "merges.txt"))

    if explicit:
        path = Path(explicit)
        if not usable(path):
            raise ValueError(f"{path} lacks vocab.json and merges.txt")
        return path

    home = Path.home()
    places = []
    if os.environ.get("LORAINSPECT_TOKENIZER"):
        places.append(Path(os.environ["LORAINSPECT_TOKENIZER"]))
    places.append(home / ".cache/lorainspect/tokenizer")
    places += sorted(home.glob(
        ".cache/huggingface/hub/models--openai--clip-vit-large-patch14/snapshots/*"))
    # Copies bundled with locally installed image generators.
    for above in Path(__file__).resolve().parents[1:5]:
        places += sorted(above.glob("ImageGen/engines/*/app/comfy/sd1_tokenizer"))
    return next((p for p in places if usable(p)), None)


def analyze_phrases(phrases, tokenizer):
    """Token breakdown and shared/unique tokens across the known phrases."""
    items = []
    for phrase in phrases:
        tokens = tokenizer.tokenize(phrase)
        items.append({"phrase": phrase, "tokens": tokens,
                      "words": split_words(phrase),
                      "single_token": len(tokens) == 1})

    owners = {}
    for item in items:
        for token in item["tokens"]:
            owners.setdefault((token["id"], token["token"]), set()).add(
                item["phrase"])

    for item in items:
        item["unique_tokens"] = list(dict.fromkeys(
            t["token"] for t in item["tokens"]
            if len(owners[(t["id"], t["token"])]) == 1))

    shared = [{"id": i, "token": t, "phrases": sorted(p)}
              for (i, t), p in owners.items() if len(p) > 1]

    pairs = []
    for a, b in combinations(items, 2):
        ids_a = [t["id"] for t in a["tokens"]]
        ids_b = [t["id"] for t in b["tokens"]]
        pairs.append({
            "phrases": [a["phrase"], b["phrase"]],
            "common_prefix_tokens": _common(ids_a, ids_b),
            "common_suffix_tokens": _common(ids_a[::-1], ids_b[::-1]),
        })
    return {"phrases": items, "shared_tokens": shared, "pairs": pairs}


def _common(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n
