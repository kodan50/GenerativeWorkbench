"""Find likely trigger words for a LoRA (SD 1.5 or SDXL).

    python find_triggers.py FILE_OR_FOLDER... [--images] [--redo] [--strength 0.8] [--top 20] [--model anime]
                                        [--phrases [--ask URL]]

Looks in these places, cheapest first:
  1. training tags and dataset folder names stored in the LoRA file
  2. triggers recorded in the file or in a file beside it (.json, .civitai.info, .txt ...)
  3. a scan of 32,000 dictionary words, plus your own from my_words.txt, against the weights
With --phrases the best words are then combined into phrases (phrases.py).
No pictures are made unless you ask with --images: then, for SD 1.5, the best candidates are
drawn with the LoRA off and on (check_words.py). Everything goes to out/result/NAME/.
--model picks what the images are drawn with: "anime" or the path of any SD 1.5 checkpoint.
It needs --images; without --model, plain SD 1.5 is used. The word scan itself does not change.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import numpy as np

import analyze
import gwb
import lib
import phrases as phrase_search

sys.path.append(str(lib.ROOT.parent))     # ModelScanner
import modeltype  # noqa: E402
from lorainspect.metadata import datasets, parse_tag_frequency  # noqa: E402
from lorainspect.triggers import documented_in_metadata, documented_in_sidecars  # noqa: E402

MY_WORDS = lib.ROOT / "my_words.txt"
MY_WORDS_DRAWN = 10
MODELS = {"anime": lib.FILES / "draw" / "Counterfeit-V2.5_fp16.safetensors"}
SCANNABLE = {"SD 1.5": "sd15", "SDXL": "sdxl"}

# training tags that describe almost any picture, so are no use as triggers
COMMON = {"1girl", "1boy", "solo", "looking at viewer", "smile", "breasts", "simple background",
          "white background", "open mouth", "long hair", "short hair", "blush", "no humans"}


def my_words():
    """Lines of my_words.txt: one word or phrase each; # starts a comment."""
    if not MY_WORDS.is_file():
        return []
    lines = (line.split("#")[0].strip().lower() for line in
             MY_WORDS.read_text(encoding="utf-8-sig", errors="replace").splitlines())
    return list(dict.fromkeys(line for line in lines if line))


def model_type(header):
    """(readable description, 'sd15' | 'sdxl' | 'other')."""
    tensors = {k: v for k, v in header.items() if k != "__metadata__"}
    described = modeltype.classify(tensors, header.get("__metadata__") or {})[0]
    for label, kind in SCANNABLE.items():
        if described.endswith(f"for {label}"):
            return described, kind
    # a LoRA with only a text-encoder part has no block names to go by
    if described.endswith("unknown family"):
        if any(k.startswith("lora_te2_") for k in tensors):
            return described, "sdxl"
        if any(k.startswith("lora_te_") for k in tensors):
            return described, "sd15"
    return described, "other"


def recorded_triggers(path, meta):
    """[(phrase, where it was written down)] and any warnings."""
    found = [(t["phrase"], t["source"]) for t in documented_in_metadata(meta)]
    warnings = []
    # both "name.json" and "name.safetensors.json" styles of sidecar
    for model in (path, path.parent / f"{path.name}.x"):
        items, problems = documented_in_sidecars(model)
        found += [(t["phrase"], t["source"]) for t in items]
        warnings += problems
    unique = {}
    for phrase, source in found:
        unique.setdefault(phrase.lower(), (phrase, source))
    return list(unique.values()), warnings


def folder_words(meta):
    """Kohya names training folders "<repeats>_<words>"; the words are often the trigger."""
    names = (re.match(r"^\d+_(.+)$", d["name"]) for d in datasets(meta))
    return list(dict.fromkeys(m[1].strip() for m in names if m and m[1].strip()))


def name_words(stem):
    """The file name, as it is and without version numbers: often the trigger itself."""
    short = re.sub(r"([_ -]*(v|e|s|epoch|step)?[-_]?\d+)+$", "", stem, flags=re.IGNORECASE)
    short = re.sub(r"(?i)[_ -]*(lora|locon)", "", short).strip("_- ")
    return [w for w in dict.fromkeys((short, stem)) if len(w) >= 3 and re.search("[A-Za-z]", w)]


def candidates(path, tags, folders, recorded, mine, scanned):
    """Words worth drawing, with where each came from."""
    out = {}

    def add(word, source):
        word = word.strip()
        if word and word.lower() not in (w.lower() for w in out):
            out[word] = source

    for phrase, source in recorded[:4]:
        add(phrase, source.split(" (")[0])
    for word in folders[:2]:
        add(word, "dataset folder name")
    for tag, _ in [x for x in tags if x[0].lower() not in COMMON][:3]:
        add(tag, "training tag")
    for word in name_words(path.stem):
        add(word, "file name")
    for word in mine[:MY_WORDS_DRAWN]:
        add(word, "my_words.txt")
    for word in scanned[:7]:
        add(word, "scan")
    return out


def reference_scans(scanner):
    """The comparison LoRAs' scans, made once and kept in out/refs/."""
    scans = {}
    for ref in sorted(lib.REFS.glob("*.safetensors")):
        cache = lib.OUT / "refs" / f"{ref.stem}.json"
        if not cache.is_file():
            print(f"  scanning the comparison LoRA {ref.stem} (once)", flush=True)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"words": scanner.words, "scores": scanner.scan(ref)}))
        scans[ref.stem] = json.loads(cache.read_text())
    return scans


def add_my_words(scans, target, path, words, scanner):
    """Score your own words against this LoRA and each comparison LoRA, and add them in."""
    cache_file = lib.OUT / "refs_my_words.json"
    cache = json.loads(cache_file.read_text()) if cache_file.is_file() else {}
    if cache.get("words") != words:
        cache = {"words": words, "scores": {}}
    for ref in sorted(lib.REFS.glob("*.safetensors")):
        if ref.stem in scans and ref.stem not in cache["scores"]:
            cache["scores"][ref.stem] = scanner.scan(ref, words)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache))
    extra = dict(cache["scores"])
    extra[target] = scanner.scan(path, words)
    for name, scan in scans.items():
        scan["words"] = scan["words"] + words
        scan["scores"] = {m: scan["scores"][m] + extra[name][m] for m in scan["scores"]}


def scan_words(kind, path, mine):
    """(words from most to least reacted to, the dictionary, how they were ranked, what phrases need)."""
    gwb.ensure(*(["sdxl"] if kind == "sdxl" else []))
    import farm
    scanner = farm.from_environment(kind)
    if scanner is None:
        import scan as vulkan   # needs the files fetched above
        print("Scanning on the graphics card...", flush=True)
        scanner = vulkan.SDXL() if kind == "sdxl" else vulkan.SD15()
    else:
        print(f"Scanning on {len(scanner.workers)} graphics card(s)...", flush=True)
    scans = {} if kind == "sdxl" else reference_scans(scanner)
    scans["this"] = {"words": scanner.words, "scores": scanner.scan(path)}
    new = [w for w in mine if w not in set(scanner.words)]
    if new and kind != "sdxl":
        add_my_words(scans, "this", path, new, scanner)
    score, words = ranking(scans), scans["this"]["words"]
    how = f"compared with {len(scans) - 1} other LoRAs" if len(scans) > 1 else "no comparison LoRAs"
    return [words[i] for i in np.argsort(-score)], scanner.words, how, (scanner, scans)


def ranking(scans):
    return analyze.compared(scans, "this") if len(scans) > 1 else analyze.alone(scans["this"])


def scorer(scanner, scans, path):
    """score_of(texts) -> {text: score}, every text on the same scale as the dictionary words."""
    def score_of(texts):
        have = set(scans["this"]["words"])
        new = [t for t in dict.fromkeys(texts) if t not in have]
        if new:
            for name, scan in scans.items():
                found = scanner.scan(path if name == "this" else lib.REFS / f"{name}.safetensors", new)
                scan["words"] = scan["words"] + new
                scan["scores"] = {m: scan["scores"][m] + found[m] for m in scan["scores"]}
        table = dict(zip(scans["this"]["words"], ranking(scans)))
        return {t: table[t] for t in texts}
    return score_of


def language_model():
    """The address of a text or vision server the workbench is running, here or on another computer, if there is one."""
    status = gwb.run("status")
    sessions = (status.get("remote") or {}).get("sessions", [])
    running = status.get("running", []) + [server for session in sessions for server in session.get("servers", [])]
    return next((s["url"] for kind in ("text", "vision") for s in running
                 if s.get("kind") == kind and s.get("url")), None)


def find_model(choice):
    """None for plain SD 1.5, else the checkpoint file; stops early if it is missing."""
    if not choice:
        return None
    if choice.lower() in MODELS:
        gwb.ensure(choice.lower())
    model = MODELS.get(choice.lower(), Path(choice)).resolve()
    if not model.is_file():
        raise SystemExit(f"No model file at {model}")
    return model


def result_folder(path, model):
    """Where one LoRA's results go. A different base model gets its own folder."""
    name = "".join(c if c.isalnum() else "_" for c in path.stem)[:60]
    if model:
        name = f"{name}__{model.stem[:30]}"
    folder = lib.ROOT / "out" / "result" / name
    marker = folder / "done.json"
    # two different LoRAs with the same file name must not share a folder
    if marker.is_file() and json.loads(marker.read_text(encoding="utf-8"))["size"] != path.stat().st_size:
        folder = folder.with_name(f"{name}_{path.stat().st_size}")
    return folder


def result(folder, top):
    """What --json reports for one LoRA."""
    found = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    return {**found, "words": found["words"][:top]}


def main(argument, images=False, strength=0.8, top=20, model=None, phrases=False, ask=None):
    model = find_model(model)
    path = Path(argument).resolve()
    header = lib.header(path)
    meta = header.get("__metadata__") or {}
    name = "".join(c if c.isalnum() else "_" for c in path.stem)[:60]
    described, kind = model_type(header)
    lines = [f"LoRA: {path.name}   type: {described}"]

    tags = parse_tag_frequency(meta).most_common(25)
    folders = folder_words(meta)
    lines.append("\n1. Training tags in the file: " +
                 (", ".join(f"{t} ({n})" for t, n in tags) if tags else "none"))
    lines.append(f"   Dataset folder names: {', '.join(folders) or 'none'}")
    recorded, warnings = recorded_triggers(path, meta)
    lines.append("\n2. Recorded triggers: " +
                 ("; ".join(f"{p} [{s}]" for p, s in recorded) if recorded else "none"))
    lines += [f"   note: {w}" for w in warnings]

    mine = my_words()
    scanned, vocabulary, found_phrases = [], [], []
    if kind == "other":
        lines.append("\n3. Scan: not supported for this model family yet (SD 1.5 and SDXL only).")
    else:
        scanned, vocabulary, how, (scanner, scans) = scan_words(kind, path, mine)
        lines.append(f"\n3. Words this LoRA reacts to most ({how}):\n")
        lines += [f"{n}. {w}{'  (yours)' if w in mine else ''}" for n, w in enumerate(scanned[:top], 1)]
        if mine:
            rank = {w: n for n, w in enumerate(scanned, 1)}
            lines.append(f"\n   Where your words rank, out of {len(scanned)}: " + ", ".join(
                f"{w} {rank[w]}" if w in rank else f"{w} (not scored: SD 1.5 only)" for w in mine))
        lines.append("\n   Expect some junk. Vague triggers (such as 'detailed') and made-up words\n"
                     "   (such as 'naturemagic') are often missed. Confirm words by making images.")
        if phrases:
            found_phrases = phrase_search.search(scanned, scorer(scanner, scans, path), ask or language_model(),
                                                 lambda text: print(f"  {text}", flush=True))
            lines.append("\n" + phrase_search.report(found_phrases))
        if hasattr(scanner, "close"):
            scanner.close()

    report = "\n".join(lines)
    folder = result_folder(path, model)
    folder.mkdir(parents=True, exist_ok=True)
    # a scan-only run must not throw away image results made earlier
    earlier, marker = None, folder / "done.json"
    if not images and marker.is_file() and (folder / "report.md").is_file():
        old = json.loads(marker.read_text(encoding="utf-8"))
        text = (folder / "report.md").read_text(encoding="utf-8")
        if old["images"] and old["size"] == path.stat().st_size and "## Image test" in text:
            earlier = old
            report += "\n\n" + text[text.index("## Image test"):]
    (folder / "report.md").write_text(report, encoding="utf-8")
    print(report)
    if images and kind == "sd15":
        import check_words
        words = candidates(path, tags, folders, recorded, mine, scanned)
        minutes = round((len(words) + 7) * 1.6)
        print(f"\nDrawing {len(words)} candidate words; roughly {minutes} minutes on a 3070 Ti...", flush=True)
        if len(mine) > MY_WORDS_DRAWN:
            print(f"Only the first {MY_WORDS_DRAWN} of your words are drawn; all of them are ranked.")
        others = json.loads(os.environ.get("TRIGGERSCAN_PAINTERS") or "[]")   # set by workbench/triggers.py
        report += "\n\n" + check_words.run(path, words, vocabulary, folder, strength, model, others)
        (folder / "report.md").write_text(report, encoding="utf-8")
        print(report[report.index("## Image test"):])
    elif images:
        print("\nNo image test: it only supports SD 1.5 so far.")
    elif kind == "sd15" and not earlier:
        print("\nNo pictures made. To compare words by picture, run this again with --images.")

    passed = None
    if images and kind == "sd15":
        rows = json.loads((folder / "scores.json").read_text())["words"]
        bar = max(r["extra"] for r in rows if r["source"] == "random control")
        passed = [r["word"] for r in rows
                  if r["source"] != "random control" and r["extra"] >= check_words.MARGIN * bar]
    written = [p for p, _ in recorded[:3]] + folders[:2] + [t for t, _ in tags if t.lower() not in COMMON][:3]
    if earlier:
        passed, strength = earlier["passed"], earlier["strength"]
    (folder / "done.json").write_text(json.dumps(
        {"size": path.stat().st_size, "strength": strength, "images": passed is not None, "kind": kind,
         "type": described, "written": list(dict.fromkeys(written)), "scan": scanned[:5],
         "passed": passed, "folder": folder.name}), encoding="utf-8")
    (folder / "result.json").write_text(json.dumps(
        {"file": str(path), "kind": kind, "type": described, "tags": tags, "folders": folders,
         "recorded": [{"phrase": p, "source": s} for p, s in recorded], "words": scanned[:100],
         "passed": passed, "phrases": found_phrases, "report": str(folder / "report.md")}), encoding="utf-8")
    print(f"\nSaved to {folder}")
    return folder


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", help="LoRA files or folders of them")
    parser.add_argument("--redo", action="store_true", help="in a folder run, do finished ones again")
    parser.add_argument("--images", "--image", "-image", "-images", action="store_true",
                        help="also draw comparison pictures (SD 1.5 only)")
    parser.add_argument("--strength", type=float, default=0.8)
    parser.add_argument("--top", type=int, default=20, help="how many scan words to list")
    parser.add_argument("--phrases", action="store_true", help="also combine the best words into phrases")
    parser.add_argument("--ask", metavar="URL", help="with --phrases: the language model server to ask")
    parser.add_argument("--model", help='"anime", or an SD 1.5 checkpoint file')
    parser.add_argument("--json", action="store_true", help="print the results as JSON; messages go to stderr")
    options = parser.parse_args()
    if options.model and not options.images:
        parser.error("--model only matters together with --images")
    settings = (options.images, options.strength, options.top, options.model, options.phrases, options.ask)
    answer_to = sys.stdout
    if options.json:
        sys.stdout = sys.stderr
    try:
        if len(options.paths) == 1 and not Path(options.paths[0]).is_dir():
            results = [result(main(options.paths[0], *settings), options.top)]
            answer = {"results": results}
        else:
            import batch
            answer = batch.main(options.paths, *settings, redo=options.redo)
    except SystemExit as stopped:
        if options.json and isinstance(stopped.code, str):
            print(json.dumps({"error": stopped.code}), file=answer_to)
        raise
    except Exception as error:
        if options.json:
            print(json.dumps({"error": f"{type(error).__name__}: {error}"}), file=answer_to)
        raise
    if options.json:
        print(json.dumps(answer), file=answer_to)
