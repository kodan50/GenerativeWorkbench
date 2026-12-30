# Finding LoRA trigger words: findings, 2026-12-26

## Short answer

The dictionary idea works for LoRAs whose triggers are **subjects or styles**. It often fails for
**vague quality words** and **made-up words**.

## Use it

    scan\find_triggers.bat  path\to\lora.safetensors      (or drag the file onto it)

It reports, in order: training tags stored in the file (often the exact answer), the `.json`
triggerWords, then the dictionary scan. SD 1.5 takes a few minutes, SDXL about 15. The report is
saved in `scan\out\`.

## How the scan works

32,230 English words are run through the text encoder, with and without the LoRA. Four
measurements of "what lights up" are averaged: how far the word moves, how strongly the changed
image-model layers respond to it, and two variations. Comparing with other LoRAs removes junk
words that react to everything. No images are needed.

## Results

Rank of the best correct word out of 32,230 (1 is perfect).

**Blind tests** (method fixed before the triggers were read):

| LoRA | Real triggers | Result |
|---|---|---|
| duoartstyle | retro art style, neon pop art style | `retro` 1, `neon` 2, `popart` 3 |
| Cute_Fashion (SDXL) | clean lineart, delicate outline, soft shading... | `outline` 2, `lines` 12, `shading` 18 |
| Silhouette | silhouette, light particles | `silhouette` 3 |
| checkpoint-e18_s378 (SDXL) | Detailed | **missed** (374) |

**Development set** (used to choose the recipe, so these flatter it): clay, ghibli, cartoon,
3D render, watercolor 1st; NatureMagic `nature` 2nd; coloring book, pixel art 5th; Minecraft 23rd;
ink-watercolor 29th; ink painting (`shuimo`) missed.

**NatureMagic**: its `.json` lists `naturemagic, magical energy, fantasy`. The file itself holds the
real training tags (`naturemagic water`, `ice`, `barrier`, `wind`, `lightning`, `spirit`,
`artifact`, `glyph`, `stone`, `aura`, `fire ball`, `large spell`). The scan never reads them, yet
lists `barrier waters winds artifact ice wind lightning spell`.

## Image proof (SD 1.5, LoRA strength 0.8)

"Change" is how different the picture is with the LoRA on (CLIP). Higher means the LoRA cares.

| LoRA | scan's top 8 | listed triggers | unrelated | opposite |
|---|---|---|---|---|
| NatureMagic | 0.360 | 0.282 | 0.238 | 0.202 |
| duoartstyle | 0.247 | 0.321 | 0.162 | 0.212 |
| Silhouette | 0.227 | 0.221 | 0.189 | 0.176 |

NatureMagic is clear. The other two point the right way but by small margins (3 seeds, 3 prompts).
A second measure ("does the LoRA strengthen the word's meaning") separated NatureMagic only.

**Anima quality LoRA** (104 images on another computer): change was 0.094 for matching words, 0.095
for opposite, 0.086 for unrelated, 0.058 with no word. It has no specific trigger: it shifts details
whatever is typed.

## What did not work

- **Joining words** to make new ones: found `cutecartoon` (5th of 24,470), otherwise mostly glued
  strong words together (`frostbarrier`).
- **Shared first word** for `naturemagic`: the LoRA does react to it (beats 98-100% of random first
  words), but the search only reached `nature` 843rd, `magic` 2,963rd after removing junk.
- **Image-model test** (`denoise_scan.py`): agreed with the dictionary scan (`water` 1st, `wind` 3rd
  of 1,948 candidates) and helped slightly when combined. Not in `find_triggers` because it is slower.

## Limits

- Small number of LoRAs; all SD 1.5 except two SDXL. Flux and Anima are not supported by the scan.
- SDXL has no comparison LoRAs, so its lists are noisier.
- A word that reacts is a candidate, not a proven trigger.

## Ideas to try next

1. More comparison LoRAs, especially SDXL.
2. Word-pair search seeded by the image-model test, for made-up words.
3. Start from the LoRA side: optimise an input that it reacts to most, then find the nearest tokens.
4. A dictionary of tagger (Danbooru-style) phrases, not only single English words.

## For GenerativeWorkbench

- `anima-base` is added to the catalog on `D:` (not committed); `MusterSupport` lacks it.
- `python -m unittest` from the root found no tests.
- `API.md` could document `"lora": [{"path": ..., "multiplier": ...}]` for `/sdcpp/v1/img_gen`.
- The shared LoRA folder on remote computers keeps LoRAs from earlier sessions.

## Credits

Scoring ideas adapted from TokenScanner (arXiv 2609.31878) and from work on discovering concepts in
LoRA adapters (arXiv 2610.18990).

## Made-up words (second round)

**New method** (`tokens.py`, `join.py`, `imprint.py`): find the word-pieces a LoRA's text encoder
remembers from training, then join them and score the whole spelling.

On the LoRAs used to tune it: `naturemagic` 64th of 136,000 spellings, `cartoonaf` 1st,
`cutecartoon` 3rd. `shuimo` missed.

On five LoRAs it was not tuned on:

| LoRA | Real triggers | Result |
|---|---|---|
| t-shirt | T shirt design, TShirtDesignAF | `shirtdesign` 1st; `TShirtDesignAF` not built |
| stickers | Sticker | many `...sticker` joins |
| coloring book | ColoringBookAF | `...coloring` joins only |
| Ghibli | Studio Ghibli, StdGBRedmAF | missed |
| watercolor | evang, watercolor | `evang` missed |

**No made-up trigger was recovered on the untuned LoRAs.** The joiner only tries two pieces, and
three of the four invented words need four or five.

**The signal is there, though** (`chain_check.py`, against 3,000 random strings with the same number
of pieces): `naturemagic`, `cutecartoonaf`, `coloringbookaf` and `tshirtdesignaf` beat 99.6-100%;
`evang` 87%; `stdgbredmaf` 31% (not remembered in a way this can see).

**Longer words (`beam.py`, up to five pieces, repeats blocked).** All six triggers were known to me, so
these are development results. `cutecartoonaf` ranked 32nd of 620,000. `naturemagic` was built but
ranked 460,662nd. `coloringbookaf`, `tshirtdesignaf`, `evang` and `stdgbredmaf` were not reached.
Beginnings like `color` do not stand out alone, and the score favours long strings of strong pieces.
The two-piece method remains the better one.

**Next idea:** start from many whole words and swap pieces, keeping changes that score higher.
Also always read the training tags in the file first: `evang` is listed there.

## Image checks can mislead

A nonsense word (`wellsvisas`) changed NatureMagic's picture more (0.71) than `naturemagic` (0.26),
in the LoRA's full style. A large change does not by itself prove a word is a trigger.
`logo` and `storybook` have no text-encoder part, so the word-piece methods cannot read them.

## Vulkan version (AMD RX 580)

`scan/vulkan/` runs the SD 1.5 dictionary scan without PyTorch (numpy, safetensors, wgpu and the
transformers tokenizer). On NatureMagic it matched the PyTorch scan: correlation 1.00000 on all eight
scores, the same top 30 words, no card errors. It took 170 s once for the base words plus 222 s per LoRA
(the GTX 1070 takes about 650 s per LoRA with PyTorch, mostly because it pads prompts to 77 tokens).

    python dictionary.py NAME=LORA.safetensors     # in scan/vulkan, writes ../out/NAME.json

This machine's ROCm cannot use the card (no PCIe atomics). Ported since: the SDXL scan (vulkan/sdxl.py, about 25 minutes per LoRA with a text-encoder part). Still not ported: word-piece search.

## Blind test on NewBatch, graded 2026-12-27

Guesses (..\GUESSES.md) were written before the evidence was opened and were not changed.
Answers are the `triggerWords` fields of the evidence sidecars. A listed trigger does not prove
the LoRA needs it, and a blank one does not prove it needs none.

16 LoRAs scanned, 8 with a listed trigger, 8 blank.

| LoRA | listed trigger | rank of it among 32,230 words | result |
|---|---|---|---|
| sulletatest | sulleta mercury, ... | mercury 1, ponytail 3; "sulleta" built from pieces | hit |
| starlight | starlight, star | stars 8, starlight 43 | hit |
| DetailedFur | fur, detailed fur, ... | fur 9, fluffy 40 | hit |
| felix-argyle | felix argyle, ... | felix 19 (not in the reported top 10) | near miss |
| cat | cat | 2647 | miss |
| Water-000010 | Water, Water-000010 | 5635 | miss |
| astolfo_pony | astolfo_(fate) | astolfo not in dictionary | miss |
| ChatGPT Dragon Girl | chatgpt | not in dictionary (dragon is 1) | miss |

Needs-trigger verdict against listed/blank: 9 of 16 (SD 1.5: 2 of 7; SDXL, i.e. "has a
text-encoder part": 7 of 9). That is no better than a coin flip; drop the score threshold.

## Image check of listed triggers (starlight, Water, cat), 2026-12-27

trigger_check.py: four prompts, six seeds, LoRA off and on at 0.8, listed trigger against
control words (960 images in out/check/, sheets out/check/NAME_0..3.jpg). Pass rule set
beforehand: the trigger's extra shift beats every control's by 20%.

| LoRA | listed word: extra (best control) | by score | seen in sheets 0 (garden) and 1 (girl reading) |
|---|---|---|---|
| Water | Water-000010 0.262, water 0.183 (bicycle 0.196) | Water-000010 passes | style is on with no word indoors; in the garden it is faint until water is typed (smoke also brings it out) |
| starlight | star 0.141, starlight 0.136 (bicycle 0.171) | fail | small star shapes in some garden pictures with the trigger and LoRA; none indoors |
| cat | cat 0.170 (dog 0.200) | fail | no cats without the word; with it, cuter and more cats, and dogs change about as much |

Lesson: whether a LoRA looks "always on" depends on the prompt, so test several scenes.
The whole-image score can miss small details. Sheets 2 and 3 were not looked at.

## Tool update, 2026-12-27: image test, your own words, more places to look

`find_triggers.bat lora.safetensors [--no-images] [--strength 0.8] [--top 20]`
writes out/result/NAME/report.md and, for SD 1.5, four comparison sheets (check_words.py).

- Reads dataset folder names and triggers recorded in the file or beside it (code copied from
  ModelScanner into scan/borrowed/). Model type comes from its modeltype.py.
- my_words.txt: your own words are ranked against the 11 comparison LoRAs; the first 10 are drawn.
- First runs (before the folder names and own words were added): NatureMagic clear success;
  sulletatest "passed" by score but the sheets looked at show a painterly shift, not the
  character; Water had no word beat the random controls. So read the sheets, not only the score.
- Dataset folder names: Water matches its listed trigger; 80Fusion is a new lead (no listed
  trigger to check it against); photo_face, photo_focus explain the cat LoRA's
  focus/photo scan hits.
- modeltype.py calls the two Anima LoRAs here "Wan (video)" and "Cosmos Predict2". Wrong, but
  neither can be scanned either way.
- Still base SD 1.5 only; anime LoRAs may need an anime checkpoint (not tried).

## Anime base model, 2026-12-27

`--model anime` uses models/anime/Counterfeit-V2.5_fp16.safetensors (gsdf, CreativeML OpenRAIL-M,
2 GB, sha256 matched the publisher's). `--model FILE` takes any SD 1.5 checkpoint. The scan is unchanged.
Scenes changed to "a woman reading in a room"; negative prompt tightened.

sulletatest, anime model: by score no word passed (sulleta mercury 0.148, bar 0.168).
By eye, reading scene: LoRA on + "sulleta mercury" gives red hair in 4 of 4 seeds, against about
1 of 4 for the word alone or the LoRA alone (sheet_sulleta_mercury.jpg). So the whole-image score
missed a character trigger. Sheets now always show words taken from tags or records.
