"""Run find_triggers on every LoRA in a folder (or several dropped files), one at a time.

Finished LoRAs are skipped next time, so a long run can be stopped and started again.
A summary of everything goes to out/result/summary.md.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import find_triggers as ft
import lib

SUMMARY = lib.ROOT / "out" / "result" / "summary.md"


def lora_files(paths):
    """([LoRA files], [other .safetensors and why they were left out])"""
    found, left_out = [], []
    for given in map(Path, paths):
        files = sorted(given.rglob("*.safetensors")) if given.is_dir() else [given]
        for path in map(Path.resolve, files):
            try:
                described = ft.model_type(lib.header(path))[0]
            except Exception as error:  # a broken or half-downloaded file must not stop the run
                left_out.append((path, "could not be read as a model file"))
                continue
            if described.startswith(("LoRA", "LoHa", "LoKr")):
                if path not in found:
                    found.append(path)
            else:
                left_out.append((path, f"not a LoRA: {described}"))
    return found, left_out


def finished(path, images, strength, model, phrases=False):
    """The saved result, if this file has already been done with these settings."""
    marker = ft.result_folder(path, model) / "done.json"
    if not marker.is_file() or not (marker.parent / "result.json").is_file():
        return None
    done = json.loads(marker.read_text(encoding="utf-8"))
    enough = not images or done["images"] or done["kind"] != "sd15"
    same = done["size"] == path.stat().st_size and (
        not (images and done["images"]) or done["strength"] == strength)
    if enough and same and phrases:
        enough = bool(json.loads((marker.parent / "result.json").read_text(encoding="utf-8")).get("phrases"))
    return done if enough and same else None


def cell(words):
    return ", ".join(words).replace("|", "/") or "-"


def write_summary(rows, left_out):
    lines = ["# Trigger scan summary", "",
             "Open each report and its sheets before trusting a word, above all for characters.", "",
             "| LoRA | type | written down in or beside the file | top scan words | passed the image test | report |",
             "|---|---|---|---|---|---|"]
    for path, done, problem in rows:
        if done is None:
            lines.append(f"| {path.stem} | FAILED: {problem.replace('|', '/')} | - | - | - | - |")
            continue
        passed = "not run" if done["passed"] is None else cell(done["passed"]) if done["passed"] else "none"
        lines.append(f"| {path.stem} | {done['type']} | {cell(done['written'])} | {cell(done['scan'])} | "
                     f"{passed} | {done['folder']} |")
    if left_out:
        lines += ["", "Left out:", ""] + [f"- {p.name}: {why}" for p, why in left_out]
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(paths, images=False, strength=0.8, top=20, model=None, phrases=False, ask=None, redo=False):
    model_file = ft.find_model(model)
    files, left_out = lora_files(paths)
    print(f"{len(files)} LoRA files to look at, {len(left_out)} other files left out.")
    if images:
        print("Each SD 1.5 LoRA takes roughly half an hour with images.")
    print("Close the window any time; finished ones are skipped next time.")
    rows = []
    for number, path in enumerate(files, 1):
        print(f"\n===== {number} of {len(files)}: {path.name}  ({time.strftime('%H:%M')})", flush=True)
        done = None if redo else finished(path, images, strength, model_file, phrases)
        problem = ""
        if done:
            print("Already done; skipping.")
        else:
            command = [sys.executable, str(lib.ROOT / "find_triggers.py"), str(path),
                       "--strength", str(strength), "--top", str(top)]
            command += ["--images"] if images else []
            command += ["--model", model] if model else []
            command += ["--phrases"] if phrases else []
            command += ["--ask", ask] if ask else []
            # one process per LoRA: a crash or a full graphics card only loses that one
            code = subprocess.run(command, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                                  stdout=sys.stderr if sys.stdout is sys.stderr else None).returncode
            done = finished(path, images, strength, model_file) if code == 0 else None
            problem = "" if done else "see the messages in the window"
        rows.append((path, done, problem))
        write_summary(rows, left_out)  # kept up to date, so a stopped run still has one
    write_summary(rows, left_out)
    failed = sum(done is None for _, done, _ in rows)
    print(f"\nAll done ({failed} failed). Summary: {SUMMARY}")
    return {"results": [ft.result(ft.result_folder(p, model_file), top) for p, done, _ in rows if done],
            "failed": [str(p) for p, done, _ in rows if done is None],
            "left_out": [{"file": str(p), "why": why} for p, why in left_out], "summary": str(SUMMARY)}
