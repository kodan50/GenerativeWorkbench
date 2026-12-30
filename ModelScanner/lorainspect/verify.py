"""
Controlled generation with stable-diffusion.cpp (Phase 4).

Each prompt is generated with and without the LoRA, using the same seeds and
settings. A phrase is of interest when it changes the picture more with the
LoRA than without it, by more than a control phrase does.
"""

import hashlib
import html
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

# Folders above this package, to find a sibling ImageGen pack.
_ABOVE = Path(__file__).resolve().parents[1:5]


def find_sd_cli(explicit=None):
    places = [explicit, os.environ.get("LORAINSPECT_SDCLI"),
              *(root / "ImageGen/stable-diffusion.cpp/build/bin/sd-cli"
                for root in _ABOVE),
              shutil.which("sd-cli")]
    for place in places:
        if place and Path(place).is_file():
            return Path(place).resolve()
    if explicit:
        raise ValueError(f"No sd-cli at {explicit}")
    raise ValueError("stable-diffusion.cpp not found; use --sd-cli FILE")


def find_clip(explicit=None):
    """A full CLIP ViT-L/14 model.safetensors, or None."""
    if explicit:
        return Path(explicit)
    pattern = ("models--openai--clip-vit-large-patch14/snapshots/*/"
               "model.safetensors")
    for root in (Path.home() / ".cache/huggingface/hub",
                 *(above / "ImageGen/cache/ondemand/a1111/huggingface/hub"
                   for above in _ABOVE)):
        found = sorted(root.glob(pattern))
        if found:
            return found[0]
    return None


def conditions(prompt, candidates, known, control):
    """[(role, phrase, full prompt)]"""
    result = [("neutral", "", prompt)]
    for role, phrases in (("known", known), ("candidate", candidates),
                          ("control", [control])):
        for phrase in phrases:
            if all(phrase.lower() != p.lower() for _, p, _ in result):
                result.append((role, phrase, f"{prompt}, {phrase}"))
    return result


def _file_id(path):
    stat = os.stat(path)
    return [str(Path(path).resolve()), stat.st_size, stat.st_mtime_ns]


def generate(settings, plan, out_dir):
    """Run sd-cli for every image not already made with the same settings."""
    out_dir = Path(out_dir)
    images, models = out_dir / "images", out_dir / "lora"
    images.mkdir(parents=True, exist_ok=True)
    models.mkdir(exist_ok=True)
    # A fixed copy name keeps odd file names out of the <lora:...> syntax.
    shutil.copyfile(settings["lora"], models / "target.safetensors")
    shared = {k: settings[k] for k in
              ("negative", "steps", "cfg", "size", "clip_skip")}
    shared["base"] = _file_id(settings["base_model"])
    shared["engine"] = _file_id(settings["sd_cli"])
    lora_id = [*_file_id(settings["lora"]), settings["weight"]]

    jobs = [(role, phrase, prompt, seed, on)
            for role, phrase, prompt in plan
            for seed in settings["seeds"] for on in (False, True)]
    results, made, started = [], 0, time.time()
    for number, (role, phrase, prompt, seed, on) in enumerate(jobs, 1):
        key = repr((shared, prompt, seed, lora_id if on else None))
        path = images / (hashlib.sha256(key.encode()).hexdigest()[:20] + ".png")
        if not path.is_file():
            text = prompt + (f" <lora:target:{settings['weight']}>" if on else "")
            partial = path.with_suffix(".part.png")
            command = [
                str(settings["sd_cli"]), "-m", str(settings["base_model"]),
                "--lora-model-dir", str(models), "-p", text,
                "-n", settings["negative"], "-W", str(settings["size"]),
                "-H", str(settings["size"]), "--steps", str(settings["steps"]),
                "--cfg-scale", str(settings["cfg"]), "-s", str(seed),
                "-o", str(partial)]
            if settings["clip_skip"]:
                command += ["--clip-skip", str(settings["clip_skip"])]
            done = subprocess.run(command, capture_output=True, text=True,
                                  errors="replace")
            log = done.stdout + done.stderr
            if done.returncode or not partial.is_file():
                raise ValueError("sd-cli failed:\n" + log[-2000:])
            if on and "LoRA tensors have been applied" not in log:
                raise ValueError("sd-cli did not report applying the LoRA")
            partial.replace(path)
            made += 1
        print(f"  [{number}/{len(jobs)}] {'LoRA ' if on else 'plain'} "
              f"seed {seed}: {prompt}  ({time.time() - started:.0f} s)",
              flush=True)
        results.append({"role": role, "phrase": phrase, "prompt": prompt,
                        "seed": seed, "lora": on,
                        "image": str(path.relative_to(out_dir))})
    shutil.rmtree(models)
    return results


def analyze(images, distance):
    """
    Per phrase and seed: how far the phrase moves the picture with the LoRA,
    minus how far it moves it without. distance(a, b) compares two images.
    """
    lookup = {(i["phrase"], i["seed"], i["lora"]): i["image"] for i in images}
    roles = {i["phrase"]: i["role"] for i in images if i["phrase"]}
    seeds = sorted({i["seed"] for i in images})

    def shift(phrase, seed, on):
        return distance(lookup[("", seed, on)], lookup[(phrase, seed, on)])

    table = {phrase: [{"seed": s, "with_lora": shift(phrase, s, True),
                       "without_lora": shift(phrase, s, False)}
                      for s in seeds]
             for phrase in roles}
    control = next(p for p, r in roles.items() if r == "control")

    def extra(row):
        return row["with_lora"] - row["without_lora"]

    result = []
    for phrase, rows in table.items():
        beyond = [extra(a) - extra(b) for a, b in zip(rows, table[control])]
        result.append({
            "phrase": phrase, "role": roles[phrase], "seeds": rows,
            "mean_with_lora": sum(r["with_lora"] for r in rows) / len(rows),
            "mean_without_lora":
                sum(r["without_lora"] for r in rows) / len(rows),
            "beyond_control": sum(beyond) / len(beyond),
            "seeds_above_control": sum(b > 0 for b in beyond),
        })
    return result


def verdict(analysis):
    """Plain statements; never claims that a phrase is a confirmed trigger."""
    lines = []
    known = [a for a in analysis if a["role"] == "known"]

    def stands_out(a):
        return a["seeds_above_control"] == len(a["seeds"])

    if not known:
        lines.append("INCONCLUSIVE as a trigger test: no known trigger was "
                     "given as a positive control (-k).")
    elif not any(map(stands_out, known)):
        lines.append("INCONCLUSIVE: no known trigger produced a measurable "
                     "effect, so candidates cannot be ranked.")
    for a in analysis:
        if a["role"] == "candidate":
            n = len(a["seeds"])
            what = ("depended on the LoRA more than the control's did in every "
                    "seed" if stands_out(a) and n >= 4 else
                    "was not consistently different from the control")
            lines.append(f"'{a['phrase']}': its effect {what} "
                         f"({a['seeds_above_control']}/{n} seeds above).")
    return lines


def contact_sheet(out_dir, images):
    """An HTML page with every image side by side."""
    seeds = sorted({i["seed"] for i in images})
    rows = {}
    for item in images:
        rows.setdefault(item["prompt"], {})[(item["seed"], item["lora"])] = item
    parts = ["<!doctype html><meta charset='utf-8'><title>LoRAInspect verify"
             "</title><style>body{font:14px sans-serif}img{width:256px}"
             "td,th{padding:3px;text-align:left}</style>"]
    for prompt, cells in rows.items():
        parts.append(f"<h3>{html.escape(prompt)}</h3><table><tr><th></th>"
                     + "".join(f"<th>seed {s}</th>" for s in seeds) + "</tr>")
        for on in (False, True):
            parts.append(f"<tr><th>{'LoRA' if on else 'plain'}</th>" + "".join(
                f"<td><img src='{cells[(s, on)]['image']}'></td>"
                for s in seeds) + "</tr>")
        parts.append("</table>")
    path = Path(out_dir) / "index.html"
    path.write_text("".join(parts), encoding="utf-8")
    return path


def run(settings, plan, out_dir, clip_path=None):
    out_dir = Path(out_dir)
    images = generate(settings, plan, out_dir)
    report = {"settings": {k: str(v) if isinstance(v, Path) else v
                           for k, v in settings.items()},
              "images": images, "sheet": str(contact_sheet(out_dir, images)),
              "analysis": None, "verdict": [], "notes": []}
    try:
        if clip_path is None:
            raise ValueError("no CLIP model found; use --clip-model FILE")
        from . import clip_vision
        weights = clip_vision.load(clip_path)
        print("  Scoring images with CLIP...", flush=True)
        vectors = {i["image"]: clip_vision.embed(
            weights, clip_vision.preprocess(out_dir / i["image"]))
            for i in images}
        report["analysis"] = analyze(
            images, lambda a, b: float(1 - vectors[a] @ vectors[b]))
        report["verdict"] = verdict(report["analysis"])
    except (ImportError, OSError, ValueError) as exc:
        report["notes"].append(f"Images were not scored: {exc}")
    (out_dir / "results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
