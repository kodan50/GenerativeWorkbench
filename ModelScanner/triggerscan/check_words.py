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
import threading
import time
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
HERE = "this computer"


def safe(word):
    return re.sub(r"[^A-Za-z0-9-]+", "_", word)[:40] or "none"


def random_words(vocabulary, taken, count=CONTROLS):
    pool = [w for w in vocabulary if len(w) >= 4 and w not in taken]
    return random.Random(0).sample(pool, count)


def picture(folder, i, word, state, seed):
    return folder / f"{i}_{safe(word)}_{state}_{seed}.jpg"


def base_folder(images_dir, painter):
    """Where a computer's pictures without any word are. Cards draw a little differently, so each has its own."""
    return images_dir if painter == HERE else images_dir / f"base_{safe(painter)}"


def draw_words(words, painters, images_dir, strength, say=print):
    """Draw every word with the LoRA off and on, shared between computers. words[0] is "" (no word).
    painters: {name: function giving an image server}, this computer first. Each takes the next word when it is
    free, so a fast card does more of them; a word stays with one card, which also draws its own pictures
    without a word to compare with. A computer that fails is left out and its word goes to another.
    Returns {word: the computer that drew it}."""
    record = images_dir / "drawn_by.json"
    drawn_by = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}

    def complete(folder, word):
        return all(picture(folder, i, word, state, s).exists()
                   for i in range(len(SCENES)) for state in ("off", "on") for s in SEEDS)

    done = {}
    for word in words[1:]:   # pictures from an earlier run are kept
        painter = drawn_by.get(word, HERE)
        if complete(images_dir, word) and complete(base_folder(images_dir, painter), ""):
            done[word] = painter
    todo = [w for w in words[1:] if w not in done]
    if not todo and complete(images_dir, ""):
        return done

    lock, first, busy, counts = threading.Lock(), threading.Event(), set(), {}

    def report():
        number = len(done) + 1
        for state in ("off", "on"):
            say(f"LoRA {state}: word {number} of {len(words)}")

    def paint(server, folder, word, redo):
        folder.mkdir(parents=True, exist_ok=True)
        for state in ("off", "on"):
            for i, scene in enumerate(SCENES):
                files = [picture(folder, i, word, state, s) for s in SEEDS]
                if redo or not all(f.exists() for f in files):
                    text = f"{word}, {scene}" if word else scene
                    drawn = server.draw(text, NEGATIVE, SEEDS[0], len(SEEDS),
                                        "target.safetensors" if state == "on" else None, strength)
                    for image, f in zip(drawn, files):
                        image.save(f, quality=88)

    def work(name, make):
        word = None
        try:
            if name != HERE:
                first.wait()   # this computer's server takes the usual port before any other is brought here
            with make() as server:
                first.set()
                paint(server, base_folder(images_dir, name), "", False)
                if name == HERE:
                    with lock:
                        report()
                while True:
                    with lock:
                        if not todo and not busy:
                            break
                        word = todo.pop(0) if todo else None
                        if word is not None:
                            busy.add(word)
                            redo = drawn_by.get(word, HERE) != name
                            drawn_by[word] = name
                            record.write_text(json.dumps(drawn_by), encoding="utf-8")
                    if word is None:   # another computer may yet fail and hand its word back
                        time.sleep(0.2)
                        continue
                    paint(server, images_dir, word, redo)
                    with lock:
                        busy.discard(word)
                        done[word] = name
                        counts[name] = counts.get(name, 0) + 1
                        report()
                    word = None
        except (Exception, SystemExit) as problem:
            with lock:
                if word is not None:
                    busy.discard(word)
                    todo.insert(0, word)
            say(f"{name} was left out: {problem}")
        finally:
            first.set()

    threads = [threading.Thread(target=work, args=item, daemon=True) for item in painters.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if len(done) < len(words) - 1:
        raise SystemExit("The pictures were not finished; see the messages above. Run it again to carry on.")
    if len(painters) > 1:
        for name, number in counts.items():
            say(f"{name} drew {number} words")
    return done


def run(path, candidates, vocabulary, folder, strength=0.8, model=None, others=()):
    """candidates: {word: where it came from}. model: a checkpoint; default plain SD 1.5.
    others: names of other computers to share the drawing with."""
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

    with tempfile.TemporaryDirectory() as loras:
        # a fixed name: odd file names stay out of the request
        shutil.copyfile(path, Path(loras) / "target.safetensors")
        painters = {HERE: lambda: gwb.ImageServer(checkpoint, loras)}
        for node in others:
            painters[node] = lambda node=node: gwb.RemoteImageServer(node, checkpoint, loras)
        drawn_by = draw_words(words, painters, images_dir, strength, say=lambda text: print(text, flush=True))

    def embed(where, word, state):   # scenes x seeds x dim
        with np.errstate(over="ignore"):   # a harmless overflow in a sigmoid
            return np.stack([np.stack([clip_vision.embed(clip_model, clip_vision.preprocess(
                picture(where, i, word, state, s))) for s in SEEDS]) for i in range(len(SCENES))])

    bases = {}
    for painter in dict.fromkeys([drawn_by[w] for w in words[1:]]):
        where = base_folder(images_dir, painter)
        bases[painter] = {state: embed(where, "", state) for state in ("off", "on")}
    features = {(w, state): embed(images_dir, w, state) for w in words[1:] for state in ("off", "on")}
    # "no word" as shown to the reader: this computer's, if it drew any
    shown_base = HERE if HERE in bases else next(iter(bases))
    plain = bases[shown_base]["on"] - bases[shown_base]["off"]
    no_word = [float(np.linalg.norm(x.mean(0))) for x in plain]
    rows = []
    for word in words[1:]:
        base = bases[drawn_by[word]]
        extra = (features[word, "on"] - base["on"]) - (features[word, "off"] - base["off"])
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
                    where = images_dir if word else base_folder(images_dir, shown_base)
                    sheet.paste(Image.open(picture(where, i, word, state, seed)).resize((size, size)),
                                (label + j * size, y))
                y += size
            y += 6
        sheet.save(folder / f"sheet_{i + 1}.jpg", quality=85)

    lines = ["## Image test",
             f"LoRA strength {strength}, {len(SCENES)} scenes, {len(SEEDS)} seeds, base model: {base_name}.", ""]
    if len(bases) > 1:
        lines += ["Drawn on several computers; each word is compared with the no-word pictures of the one that drew it.",
                  ""]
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
