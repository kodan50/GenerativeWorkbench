"""Draw candidate words with an SD 1.5 LoRA off and on, and report which ones help.

Used by find_triggers.py. The pictures come from the workbench's image server. Each word is
compared with random dictionary words drawn the same way, so a word only "helps" if it does
clearly more than a word picked by chance.
"""
import hashlib
import json
import random
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import gwb
import lib

sys.path.append(str(lib.ROOT.parent))     # ModelScanner: LoRAInspect's CLIP image model
from lorainspect import clip_vision       # noqa: E402

SCENES = ["a garden", "a woman reading in a room", "a city street at night", "a table by a window"]
NEGATIVE = "nsfw, nude, explicit, child, lowres, blurry, watermark"
SEEDS = [11, 12, 13, 14]   # one batch of four: the server counts up from the first
CONTROLS = 6
MARGIN = 1.2  # a word must beat the best random word by this much


def safe(word):
    return re.sub(r"[^A-Za-z0-9-]+", "_", word)[:40] or "none"


def random_words(vocabulary, taken, count=CONTROLS):
    pool = [w for w in vocabulary if len(w) >= 4 and w not in taken]
    return random.Random(0).sample(pool, count)


def run(path, candidates, vocabulary, folder, strength=0.8, model=None):
    """candidates: {word: where it came from}. model: a checkpoint; default plain SD 1.5."""
    gwb.ensure("images")
    checkpoint = model or lib.CHECKPOINT
    clip_model = clip_vision.load(lib.FILES / "clip-l14" / "model.safetensors")
    # the folder name carries everything that changes a picture, so old ones are never reused
    base_name = model.stem if model else "SD 1.5"
    settings = hashlib.sha1(f"{SCENES}{NEGATIVE}{base_name}".encode()).hexdigest()[:8]
    images_dir = folder / f"images_{path.stat().st_size}_{strength}_{settings}"
    images_dir.mkdir(parents=True, exist_ok=True)

    controls = random_words(vocabulary, set(candidates))
    words = [""] + list(candidates) + controls

    def file(i, word, state, seed):
        return images_dir / f"{i}_{safe(word)}_{state}_{seed}.jpg"

    features = {}  # (word, state) -> scenes x seeds x dim
    with tempfile.TemporaryDirectory() as loras:
        # a fixed name: odd file names stay out of the request
        shutil.copyfile(path, Path(loras) / "target.safetensors")
        with gwb.ImageServer(checkpoint, loras) as server:
            for state in ("off", "on"):
                for number, word in enumerate(words):
                    per_scene = []
                    for i, scene in enumerate(SCENES):
                        files = [file(i, word, state, s) for s in SEEDS]
                        if not all(f.exists() for f in files):
                            text = f"{word}, {scene}" if word else scene
                            drawn = server.draw(text, NEGATIVE, SEEDS[0], len(SEEDS),
                                                "target.safetensors" if state == "on" else None, strength)
                            for image, f in zip(drawn, files):
                                image.save(f, quality=88)
                        with np.errstate(over="ignore"):   # a harmless overflow in a sigmoid
                            per_scene.append(np.stack(
                                [clip_vision.embed(clip_model, clip_vision.preprocess(f)) for f in files]))
                    features[word, state] = np.stack(per_scene)
                    print(f"LoRA {state}: word {number + 1} of {len(words)}", flush=True)

    plain = features["", "on"] - features["", "off"]
    no_word = [float(np.linalg.norm(x.mean(0))) for x in plain]
    rows = []
    for word in words[1:]:
        extra = (features[word, "on"] - features["", "on"]) - (features[word, "off"] - features["", "off"])
        rows.append({"word": word, "source": candidates.get(word, "random control"),
                     "extra": float(np.linalg.norm(extra.mean((0, 1)))),
                     "by_scene": [float(np.linalg.norm(x.mean(0))) for x in extra]})
    bar = max(r["extra"] for r in rows if r["word"] in controls)
    tested = sorted((r for r in rows if r["word"] not in controls), key=lambda r: -r["extra"])
    helps = [r for r in tested if r["extra"] >= MARGIN * bar]

    # sheets: no word, the three strongest candidates, words the file or you named (the score
    # can miss a character's details, so these are always shown) and the strongest random word
    named = [r for r in tested[3:] if r["source"] not in ("scan", "file name")]
    shown = [""] + [r["word"] for r in tested[:3] + named[:4]]
    shown.append(max((r for r in rows if r["word"] in controls), key=lambda r: r["extra"])["word"])
    size, label = 192, 160
    for i in range(len(SCENES)):
        sheet = Image.new("RGB", (label + len(SEEDS) * size, len(shown) * (2 * size + 6)), "white")
        draw = ImageDraw.Draw(sheet)
        y = 0
        for word in shown:
            for state in ("off", "on"):
                note = " (random)" if word in controls else ""
                draw.text((8, y + size // 2), f"{word or '(no word)'}{note}\nLoRA {state}", fill="black")
                for j, seed in enumerate(SEEDS):
                    sheet.paste(Image.open(file(i, word, state, seed)).resize((size, size)),
                                (label + j * size, y))
                y += size
            y += 6
        sheet.save(folder / f"sheet_{i + 1}.jpg", quality=85)

    lines = ["## Image test",
             f"LoRA strength {strength}, {len(SCENES)} scenes, {len(SEEDS)} seeds, base model: {base_name}.", ""]
    if helps:
        lines.append("**Words that did clearly more than random words:** " +
                     ", ".join(f"`{r['word']}` ({r['source']})" for r in helps))
    else:
        lines.append("**No tested word did clearly more than a random word.** The LoRA may need none, "
                     "or its word was not among those tested, or its effect is too small for this score. "
                     "Check the sheets.")
    lines += ["", "How much the LoRA changes the pictures with no word typed "
                  "(0 is none; compare the scenes with each other):", ""]
    lines += [f"- sheet_{i + 1}.jpg, \"{scene}\": {value:.3f}" for i, (scene, value) in
              enumerate(zip(SCENES, no_word))]
    lines += ["", f"Extra effect of each word (the best random word scored {bar:.3f}):", "",
              "| word | from | extra |", "|---|---|---|"]
    lines += [f"| {r['word']} | {r['source']} | {r['extra']:.3f} |" for r in tested]
    lines += ["", "The score compares whole pictures and can miss small details, so look at the sheets."]
    (folder / "scores.json").write_text(json.dumps({"no_word": no_word, "words": rows}, indent=1))
    return "\n".join(lines)
