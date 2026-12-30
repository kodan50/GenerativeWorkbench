# LoRAInspect

Inspects Stable Diffusion LoRA files and analyses trigger phrases: metadata,
tokens, weights, and with/without-LoRA image tests. Python 3, standard library
only, except `--stats` and `--sweep`, which need NumPy, and `--verify` scoring
(see below).

```bash
python3 LoRAInspect.py model.safetensors
python3 LoRAInspect.py loras/ -j report.json -q
python3 LoRAInspect.py model.safetensors -k "silverfox" -k "silverfox character" \
    --base-model base.safetensors
```

`python3 -m lorainspect` works too. Tests: `python3 -m unittest discover -s tests -t .`

## Weight analysis

`--weights` reads only the header: modules, components (text encoder or
UNet/diffusion), layer kind, block and rank. `--stats` also reads the weights,
one module at a time, and adds:

- **alpha** as stored in the file
- **RMS**: root-mean-square of each module's weight delta, `alpha/rank * up @ down`,
  at LoRA strength 1. Not relative to the base model's weights.
- **effective rank**: how many directions of the delta carry its energy
  (between 1 and the rank)

LoHa modules, and LoRA or LoKr modules with an extra middle tensor, get no
statistics. Norms exclude DoRA rescaling. Per-module values are in the JSON export.
All-zero modules are reported. In the SD1.x files here these are the last text
encoder layer, which clip-skip 2 training never uses.

None of this identifies trigger words.

## Word sweep (SD1.x, experimental)

The sweep did not pass its tests for finding trigger words. Do not treat its
ranking as a list of triggers.

```bash
python3 LoRAInspect.py lora.safetensors --sweep --base-model sd15.safetensors \
    -k "known phrase" -j sweep.json
```

Applies the LoRA to the CLIP text encoder and ranks every whole alphabetic word
by the relative change in its output. `-k` phrases do not influence the ranking
of other words; the report says where they landed. `--candidates FILE` adds your
own phrases. Needs NumPy; expect tens of minutes on an older CPU. Results without
the LoRA are cached in `~/.cache/lorainspect/base`.

Words are tested alone, without other prompt text. SDXL is not supported, and a
LoRA without text encoder weights cannot be swept.

## Verification

```bash
python3 LoRAInspect.py lora.safetensors --verify --base-model sd15.safetensors \
    --try nature -k "known trigger"
```

Generates each prompt with and without the LoRA over several seeds, using
stable-diffusion.cpp. Conditions: the prompt alone, plus each `-k` phrase, each
`--try` candidate and a `--control` phrase. Without `--try`, the file's own
candidates are used. Results go to `lorainspect-runs/<name>/`: `index.html`
(all images side by side), `results.json` and the images. Rerunning reuses
images made with identical settings.

Scoring (NumPy, Pillow and a full CLIP ViT-L/14 model) measures how far adding a
phrase moves the image embedding, with the LoRA and without. "vs control" is the
extra movement with the LoRA, minus the same figure for the control phrase.
With no working `-k` trigger the run is inconclusive as a trigger test. With
four seeds, chance alone puts a phrase above the control in all four about one
time in sixteen. Look at the images as well as the numbers.

## What the labels mean

| Label | Meaning |
|---|---|
| KNOWN | You supplied it with `-k` |
| CONFIRMED | Documented as a trigger in metadata or a sidecar file (not tested by this tool) |
| CANDIDATE | Taken from a Kohya dataset folder name; untested |
| UNKNOWN | Nothing documents a trigger |

Training tag frequency is listed but never treated as a trigger.
Sidecar files read: `<model>.civitai.info`, `.cm-info.json`, `.json`, `.info`,
`.preview.json` and `.txt`. To record a trigger from a download page, put it in
`<model>.txt`, one phrase per line or comma separated.

## Tokenizer

`-k` needs a CLIP `vocab.json` and `merges.txt`. Search order: `--tokenizer DIR`,
`$LORAINSPECT_TOKENIZER`, `~/.cache/lorainspect/tokenizer`, the Hugging Face cache,
then ComfyUI under a nearby `ImageGen/engines/`. Nothing is downloaded.
Prompt syntax such as `(word:1.2)` is tokenized literally.
Other text encoders (SD3, Flux, Wan, Z-Image, Qwen-Image, LTX) are not analysed.

## Embedding comparison

`--base-model` reports cosine similarity between phrases' mean token embeddings.
It runs no text encoder layers and applies no LoRA, so it says nothing about
whether a phrase activates anything.

## JSON

An object with `version`, `known_triggers`, `token_analysis`,
`embedding_similarity` and `files` (version 1.0 wrote a bare list).
