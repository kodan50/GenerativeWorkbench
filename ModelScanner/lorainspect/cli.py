"""Command-line interface."""

import argparse
import json
import sys
from pathlib import Path

from . import VERSION, embeddings, reporting, sweep, verify
from . import metadata as md
from . import tokenizer_analysis as ta
from .inspector import inspect_file
from .safetensors_reader import read_header


def scan_path(path):
    """Find Safetensors files in a file or directory."""
    if path.is_file():
        return [path] if path.suffix.lower() == ".safetensors" else []
    return sorted(p for p in path.rglob("*")
                  if p.is_file() and p.suffix.lower() == ".safetensors")


def _non_negative(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _mismatches(results, base_model):
    """Warn where the token or embedding analysis does not suit a LoRA."""
    families = {r["family"] for r in results if r["kind"] == "lora"}
    other = sorted(families & {"SD3", "Flux", "Wan", "Z-Image",
                              "Qwen-Image", "LTX-Video"})
    if other:
        yield (f"{', '.join(other)} LoRA(s) found; their main text encoder is "
               "not analysed, so the CLIP tokens above may not apply.")
    if base_model:
        try:
            base = md.checkpoint_family(read_header(base_model)[1])
        except (OSError, ValueError):
            return  # already reported by the embedding comparison
        differing = sorted(f for f in families if f and base and f != base)
        if differing:
            yield (f"Base model is {base} but LoRA(s) are "
                   f"{', '.join(differing)}; embedding results may not apply.")


def _sweep(args, known, info):
    directory = ta.find_tokenizer(args.tokenizer)
    if directory is None:
        raise ValueError("No CLIP tokenizer found; use --tokenizer DIR")
    extra = []
    if args.candidates:
        text = args.candidates.read_text(encoding="utf-8")
        extra = [line.strip() for line in text.splitlines() if line.strip()]
    skip = args.clip_skip
    if skip is None:
        stored = str(md.value_of(info["metadata"], "ss_clip_skip"))
        skip = 1 if stored == "1" else 2
    return sweep.sweep(args.path, args.base_model,
                       ta.ClipTokenizer(directory), known, extra, skip)


def _verify(args, known, info):
    if info["status"] != "OK" or info["kind"] != "lora":
        raise ValueError("--verify needs a readable LoRA file")
    candidates = args.candidates_try or [
        c["phrase"] for c in info["candidates"]]
    if not candidates and not known:
        raise ValueError("Nothing to test; give --try PHRASE")
    skip = args.clip_skip
    if skip is None:
        stored = str(md.value_of(info["metadata"], "ss_clip_skip"))
        skip = int(stored) if stored in ("1", "2") else None
    settings = {
        "sd_cli": verify.find_sd_cli(args.sd_cli),
        "base_model": args.base_model.resolve(), "lora": args.path.resolve(),
        "weight": args.lora_weight, "negative": args.negative,
        "steps": args.steps, "cfg": args.cfg, "size": args.size,
        "clip_skip": skip, "seeds": list(range(42, 42 + args.seeds)),
    }
    plan = verify.conditions(args.prompt, candidates, known, args.control)
    out = args.out or Path("lorainspect-runs") / args.path.stem
    print(f"\nGenerating up to {len(plan) * args.seeds * 2} images in {out}")
    return verify.run(settings, plan, out,
                      verify.find_clip(args.clip_model))


def build_parser():
    p = argparse.ArgumentParser(
        prog="lorainspect",
        description="Inspect LoRA metadata and analyse trigger phrases.")
    p.add_argument("path", type=Path, help="Safetensors file or directory")
    p.add_argument("-k", "--known-trigger", action="append", default=[],
                   metavar="PHRASE", help="known trigger phrase (repeatable)")
    p.add_argument("--tokenizer", type=Path, metavar="DIR",
                   help="folder with CLIP vocab.json and merges.txt")
    p.add_argument("--base-model", type=Path, metavar="FILE",
                   help="base checkpoint, to compare token embeddings")
    p.add_argument("-w", "--weights", action="store_true",
                   help="analyse LoRA structure (reads the header only)")
    p.add_argument("-s", "--stats", action="store_true",
                   help="also compute weight statistics (needs NumPy)")
    p.add_argument("--sweep", action="store_true",
                   help="rank words by the LoRA's text encoder effect "
                        "(SD1.x; needs --base-model and NumPy; slow)")
    p.add_argument("--candidates", type=Path, metavar="FILE",
                   help="extra phrases for --sweep, one per line")
    p.add_argument("--clip-skip", type=int, choices=(1, 2),
                   help="for --sweep and --verify (default: from metadata)")
    p.add_argument("--top", type=_non_negative, default=40,
                   help="sweep results shown (default: 40)")
    g = p.add_argument_group("verification (generates images)")
    g.add_argument("--verify", action="store_true",
                   help="compare images with and without the LoRA "
                        "(needs --base-model and stable-diffusion.cpp)")
    g.add_argument("--try", action="append", default=[], dest="candidates_try",
                   metavar="PHRASE", help="candidate to test (repeatable; "
                   "default: the file's candidates)")
    g.add_argument("--control", default="today",
                   help="phrase not expected to matter (default: today)")
    g.add_argument("--prompt", default="a photo of a landscape")
    g.add_argument("--negative", default="text, watermark, nsfw")
    g.add_argument("--seeds", type=int, default=4, help="default: 4")
    g.add_argument("--steps", type=int, default=20)
    g.add_argument("--cfg", type=float, default=7.0)
    g.add_argument("--size", type=int, default=512)
    g.add_argument("--lora-weight", type=float, default=1.0)
    g.add_argument("--out", type=Path, help="default: lorainspect-runs/<name>")
    g.add_argument("--sd-cli", type=Path)
    g.add_argument("--clip-model", type=Path,
                   help="full CLIP ViT-L/14 model.safetensors, for scoring")
    p.add_argument("--no-sidecar", action="store_true",
                   help="ignore .civitai.info/.json files next to models")
    p.add_argument("-n", "--limit", type=_non_negative, default=30,
                   help="training tags shown per file (default: 30)")
    p.add_argument("-j", "--json", type=Path, help="export results to JSON")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="suppress per-file reports")
    p.add_argument("--version", action="version", version=VERSION)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)

    if not args.path.exists():
        print(f"Error: Path does not exist: {args.path}", file=sys.stderr)
        return 1
    if args.base_model and not (args.known_trigger or args.sweep
                                or args.verify):
        print("Error: --base-model needs --known-trigger, --sweep or --verify",
              file=sys.stderr)
        return 1
    if args.sweep and not (args.base_model and args.path.is_file()):
        print("Error: --sweep needs --base-model and a single LoRA file",
              file=sys.stderr)
        return 1
    if args.verify and not (args.base_model and args.path.is_file()
                            and args.seeds > 0):
        print("Error: --verify needs --base-model, a single LoRA file and "
              "at least one seed", file=sys.stderr)
        return 1
    files = scan_path(args.path)
    if not files:
        print("No Safetensors files found.")
        return 1

    print(f"LoRAInspect v{VERSION}\nFound {len(files)} Safetensors file(s).")
    failed = False
    known = list(dict.fromkeys(
        k.strip() for k in args.known_trigger if k.strip()))
    report = {"version": VERSION, "known_triggers": known,
              "token_analysis": None, "embedding_similarity": None,
              "files": []}

    if known:
        try:
            directory = ta.find_tokenizer(args.tokenizer)
            if directory is None:
                raise ValueError("No CLIP tokenizer found; use --tokenizer DIR")
            analysis = ta.analyze_phrases(known, ta.ClipTokenizer(directory))
            report["token_analysis"] = analysis
            reporting.print_tokens(analysis, directory)
            if args.base_model and not args.verify:
                similarity = embeddings.compare(args.base_model, analysis)
                report["embedding_similarity"] = similarity
                reporting.print_embeddings(similarity)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Token analysis failed: {exc}", file=sys.stderr)
            failed = True

    for file in files:
        result = inspect_file(file, known, sidecars=not args.no_sidecar,
                              weights=args.weights, stats=args.stats)
        report["files"].append(result)
        # In a batch, non-LoRAs are only counted in the summary.
        if not args.quiet and (result["kind"] != "other" and
                               result["kind"] != "checkpoint" or len(files) == 1):
            reporting.print_file(result, args.limit)
    if known:
        for warning in _mismatches(report["files"], args.base_model):
            print(f"\nWarning: {warning}")
            report.setdefault("warnings", []).append(warning)

    if args.sweep:
        try:
            result = _sweep(args, known, report["files"][0])
            report["sweep"] = result
            reporting.print_sweep(result, args.top)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Sweep failed: {exc}", file=sys.stderr)
            failed = True

    if args.verify:
        try:
            result = _verify(args, known, report["files"][0])
            report["verify"] = result
            reporting.print_verify(result)
        except (OSError, ValueError) as exc:
            print(f"Verification failed: {exc}", file=sys.stderr)
            failed = True

    reporting.print_summary(report["files"])

    if args.json:
        try:
            with args.json.open("w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, ensure_ascii=False)
            print(f"\nJSON report saved: {args.json}")
        except OSError as exc:
            print(f"JSON export failed: {exc}", file=sys.stderr)
            return 1

    failed |= any(r["status"] != "OK" for r in report["files"])
    return 1 if failed else 0
