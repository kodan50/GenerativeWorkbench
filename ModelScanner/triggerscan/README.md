# triggerscan: find likely trigger words for a LoRA

    find_triggers.bat FILE_OR_FOLDER          (or drag it onto the file)
    workbench triggers FILE_OR_FOLDER... [--images] [--model anime|FILE] [--strength 0.8] [--top 20] [--redo]
                       [--phrases [--ask URL]] [--on NAME,NAME]

It reads the tags, dataset folder names and recorded triggers, then scans about 32,000 dictionary
words (plus yours in `my_words.txt`) against the weights. SD 1.5 and SDXL only. Pictures are made
only with `--images` (SD 1.5 only): each candidate with the LoRA off and on. Drag and drop for
that: `find_triggers_images.bat` and `find_triggers_images_anime.bat`. A folder is worked through
one LoRA at a time, finished ones are skipped, and `out/result/summary.md` lists the outcome.

## Phrases (`--phrases`)
Every pair of 32,000 words is about a billion prompts, so only the words the LoRA already reacts to are
combined: every ordered pair of the best 30, then the best pairs grown by one word, each scored like a word.
The report shows each phrase beside its best single word and beside the same words listed with commas, so you
can see whether joining them adds anything. A language model, if one is running as a `text` or `vision`
server (or given with `--ask`), writes more phrases from the best 60 words and drops combinations that are not
real phrases. Without one, nothing checks that a phrase makes sense, and the report says so.

A phrase is not the sum of its words: the text encoder reads left to right, so "painting" after "oil" comes
out differently from "painting" alone.

The scan's best "words" include fragments of words (`stown`, `atories`). With a language model running,
only the real words among them are joined into phrases; the single-word list still shows them all.

## More than one graphics card (`workbench triggers ... --on`)
`--on server4,server1` shares the scan between every graphics card of those Muster computers;
add `this` for this computer's card too, or say `all` for every other computer that is on and free. Each
computer is claimed for the run, gets the scan's code and model files from here, and sets up the add-on
(it downloads the Python packages itself). Words go out in batches as cards come free. A card that fails is
left out and its batch goes to another.

With `--images`, the other computers named draw test pictures too, from this computer's checkpoint. Each takes
the next word when it is free and draws its own pictures without a word to compare with, since cards differ a
little. A computer with an open `workbench remote` session or an image server running is left alone. If a run is
ended from outside, `workbench remote stop --on NAME` stops what it started there.

A 4 GB card can do SDXL, only just. A card that cannot is left out and the others do its share.

## How far to trust it
It suggests words; it does not reliably recover an official trigger, and it cannot tell from the
file whether one is needed. The picture score compares whole images and has missed a real
character trigger, so look at the sheets. Measurements are in `REPORT.md`. Some file names there
refer to local LoRAs and research scripts that are not in this folder.

## Setup
Nothing to do by hand. The first time you run a `.bat`, it shows what the workbench would install
(Python packages from PyPI and model files from huggingface.co, all pinned and checksummed, listed in
`addon.toml`) and asks before downloading. More is asked for only when first needed:

| When | Model files |
| --- | --- |
| first run | 2.9 GB: one SD 1.5 checkpoint and 10 public comparison LoRAs |
| `--images` | 1.7 GB: CLIP L/14 (and the workbench's image program); draws with the same checkpoint |
| `--model anime` | 2.1 GB: Counterfeit-V2.5 |
| first SDXL LoRA | 6.8 GB: SDXL text encoders and UNet |

No PyTorch: the scan runs on any graphics card with Vulkan, and pictures come from the workbench's
image server, which is started and stopped by the tool. It will not stop a server that is already
running; stop it yourself first. The very first SD 1.5 scan also scans the comparison LoRAs, about
10 minutes on an RTX 3070 Ti; after that a scan takes about a minute. An SDXL scan takes about 7 minutes, and the
first one is longer and leaves a 2 GB file, `out/sdxl_base.npz`, that later ones reuse. Pictures for one LoRA take
about half an hour.

`REPORT.md` was measured with the earlier PyTorch version, with an eleventh comparison LoRA (a private
file) and pictures drawn by diffusers, so its picture scores will not match these exactly.
