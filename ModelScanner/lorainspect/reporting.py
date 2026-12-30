"""Terminal output. Text taken from files is escaped before printing."""

from .metadata import DISPLAY_FIELDS, value_of
from .weight_analysis import COMPONENTS

WIDTH = 72


def safe(text):
    """Neutralise control characters (e.g. terminal escapes) in file data."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def heading(title):
    print(f"\n{'=' * WIDTH}\n{safe(title)}\n{'=' * WIDTH}")


def print_tokens(analysis, tokenizer_dir):
    heading("KNOWN TRIGGER TOKEN ANALYSIS")
    print(f"  Tokenizer: CLIP BPE from {safe(tokenizer_dir)}")
    for item in analysis["phrases"]:
        tokens = " ".join(f"{safe(t['token'])}({t['id']})" for t in item["tokens"])
        form = "single token" if item["single_token"] else (
            f"{len(item['tokens'])} tokens")
        print(f"\n  [KNOWN] {safe(item['phrase'])}  ({form})")
        print(f"    {tokens or '(no tokens)'}")
        if len(analysis["phrases"]) > 1:
            unique = " ".join(map(safe, item["unique_tokens"])) or "none"
            print(f"    Unique to this phrase: {unique}")

    if len(analysis["phrases"]) > 1:
        print("\n  Shared tokens:")
        for s in analysis["shared_tokens"]:
            print(f"    {safe(s['token'])}({s['id']}): "
                  f"{', '.join(map(safe, s['phrases']))}")
        if not analysis["shared_tokens"]:
            print("    none")
    print("\n  '</w>' ends a word. Shared tokens are not evidence that they")
    print("  cause activation.")


def print_embeddings(results):
    heading("TOKEN EMBEDDING SIMILARITY (base model only, no LoRA)")
    for encoder in results:
        print(f"\n  {safe(encoder['tensor'])}  (width {encoder['width']})")
        for s in encoder["similarities"]:
            a, b = map(safe, s["phrases"])
            print(f"    {s['cosine']:+.3f}  {a}  <->  {b}")
        if not encoder["similarities"]:
            print("    Needs at least two known phrases.")


def print_file(result, max_tags=30):
    heading(f"FILE: {result['file']}")
    if result["status"] == "ERROR":
        print("[ERROR]")
        for warning in result["warnings"]:
            print(f"  {safe(warning)}")
        return
    if result["kind"] != "lora":
        print(f"  Not a LoRA ({result['kind']}); skipped.")
        return

    metadata = result["metadata"]
    print("\n[MODEL INFORMATION]")
    if result["family"]:
        print(f"  Family: {result['family']}  "
              f"({safe(result['family_evidence'])})")
    else:
        print("  Family: unknown")
    counts = result["components"]
    print(f"  Tensors: {counts.get('text_encoder', 0)} text encoder, "
          f"{counts.get('unet', 0)} UNet/diffusion, {counts.get('other', 0)} other")
    for key, label in DISPLAY_FIELDS.items():
        value = value_of(metadata, key)
        if value is not None:
            print(f"  {label}: {safe(value)}")

    print("\n[DOCUMENTED TRIGGERS]")
    for t in result["triggers"]:
        print(f"  [CONFIRMED] {safe(t['phrase'])}\n      from {safe(t['source'])}")
    if not result["triggers"]:
        print("  [UNKNOWN] None explicitly documented.")

    if result["candidates"]:
        print("\n[CANDIDATES - untested]")
        for c in result["candidates"]:
            print(f"  [CANDIDATE] {safe(c['phrase'])}")
            for line in c["evidence"]:
                print(f"      {safe(line)}")

    print("\n[TRAINING TAG FREQUENCY]")
    tags = list(result["tags"].items())
    if tags:
        print(f"  {'TAG':<42} {'COUNT':>10}\n{'-' * WIDTH}")
        for tag, count in tags[:max_tags]:
            print(f"  {safe(tag)[:42]:<42} {count:>10g}")
        if len(tags) > max_tags:
            print(f"\n  ... and {len(tags) - max_tags} more tags.")
    else:
        print("  No training tag data available.")

    if "weights" in result:
        print_weights(result["weights"])

    if result["warnings"]:
        print("\n[NOTES]")
        for warning in result["warnings"]:
            print(f"  ! {safe(warning)}")


def _rms(value):
    return "-" if value is None else f"{value:.2e}"


def _table(title, groups, stats):
    print(f"\n  {title:<26} {'MODULES':>7}" +
          (f" {'MEDIAN RMS':>11} {'MAX RMS':>10}" if stats else ""))
    for name, g in groups.items():
        row = f"  {safe(name):<26} {g['modules']:>7}"
        if stats:
            row += f" {_rms(g['median_rms']):>11} {_rms(g['max_rms']):>10}"
        print(row)


def print_weights(weights):
    summary, stats = weights["summary"], weights["has_statistics"]
    print("\n[WEIGHT ANALYSIS]")
    print("  Algorithms: " + ", ".join(
        f"{k} ({v})" for k, v in summary["algorithms"].items()))
    if not summary["has_text_encoder"]:
        print("  No text encoder weights in this file.")
    for key, c in summary["components"].items():
        print(f"\n  -- {COMPONENTS[key]} --")
        ranks = ", ".join(f"{k} (x{v})" for k, v in c["ranks"].items())
        print(f"  Rank: {ranks or '-'}")
        if stats:
            alphas = ", ".join(f"{k} (x{v})" for k, v in c["alphas"].items())
            print(f"  Alpha: {alphas or 'not stored'}")
            if c["median_effective_rank"]:
                print(f"  Median effective rank: {c['median_effective_rank']:.1f}")
        _table("BY KIND", c["by_kind"], stats)
        _table("BY BLOCK", c["by_block"], stats)
    if summary["largest"]:
        print("\n  Largest changes (RMS per element of the weight delta):")
        for m in summary["largest"]:
            print(f"    {_rms(m['rms'])}  {safe(m['name'])}")
    if stats:
        print("\n  RMS is the size of the change, not relative to the base model.")
        print("  It does not show which words activate the LoRA.")


def print_sweep(result, top):
    heading("WORD SWEEP - candidates only, untested")
    print(f"  Base model: {safe(result['base_model'])}")
    print(f"  Ranked {result['ranked_phrases']} phrases, clip skip "
          f"{result['clip_skip']}; median change {result['median_score']:.3f}\n")
    for n, item in enumerate(result["ranking"][:top], 1):
        print(f"  {n:>4}  {item['score']:.3f}  [CANDIDATE] {safe(item['phrase'])}")
    if result["known"]:
        print("\n  Where the known triggers landed:")
        for k in result["known"]:
            print(f"    [KNOWN] {safe(k['phrase'])}: rank {k['rank']} of "
                  f"{result['ranked_phrases']}, change {k['score']:.3f}")
    print("\n  The change shows that training affected how a word is read.")
    print("  It does not show that the word activates the LoRA.")


def print_verify(result):
    heading("EXPERIMENT")
    if result["analysis"]:
        print("  How far adding the phrase moves the picture (CLIP distance)\n")
        print(f"  {'PHRASE':<24} {'ROLE':<10} {'PLAIN':>7} {'LoRA':>7} "
              f"{'vs CONTROL':>11} {'SEEDS':>6}")
        for a in result["analysis"]:
            row = (f"  {safe(a['phrase'])[:24]:<24} {a['role']:<10} "
                   f"{a['mean_without_lora']:>7.3f} {a['mean_with_lora']:>7.3f}")
            if a["role"] != "control":
                row += (f" {a['beyond_control']:>+11.3f} "
                        f"{a['seeds_above_control']:>4}/{len(a['seeds'])}")
            print(row)
        print()
        for line in result["verdict"]:
            print(f"  {safe(line)}")
        print("\n  These are associations, not proof that a phrase is a trigger.")
    for note in result["notes"]:
        print(f"  ! {safe(note)}")
    print(f"\n  Look at the images: {safe(result['sheet'])}")


def print_summary(results):
    ok = [r for r in results if r["status"] == "OK"]
    loras = [r for r in ok if r["kind"] == "lora"]
    heading("SCAN SUMMARY")
    print(f"  Files scanned:           {len(results)}")
    print(f"  LoRAs:                   {len(loras)}")
    print(f"  Other files (skipped):   {len(ok) - len(loras)}")
    print(f"  Failed:                  {len(results) - len(ok)}")
    print(f"  With documented trigger: {sum(bool(r['triggers']) for r in loras)}")
    print("=" * WIDTH)
