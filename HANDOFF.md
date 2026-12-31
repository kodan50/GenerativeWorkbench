# Handoff (2026-12-13)

For the next session. [README.md](README.md) has the commands. The owner removed DESIGN.md
on 2026-12-13 after taking what they wanted from it; it is in git history. Branch `windows-rewrite` (pushed). `main` is the old
Linux version and is untouched.

## Launchers no longer reinstall Python on every command (2026-12-30)

`workbench.cmd` / `workbench.sh` ran `uv python install 3.12` each time. On Windows that rewrites the link to Python
even when it is installed, so a command starting at that moment failed ("python312.dll was not found", or a missing
standard module). Now they install only when `uv python find` finds nothing.

- Tried on Windows, `--help`, 600 runs 12 at once: old launcher 406 succeeded, new one 600.
- `workbench.sh`: its branches were tried with a stand-in `uv` in Git Bash, not on Linux.
- Newer 3.12 patch releases are no longer picked up by themselves (`uv python upgrade 3.12`, with the
  workbench's `UV_PYTHON_INSTALL_DIR`, gets them).

## TO-DO: show this computer's own dropped card in Muster (asked 2026-12-26, not started)

The owner's Windows PC had its card marked (dropped twice while running an image model; `workbench health` shows it, and
`get` refuses with "marked as faulty"), but `muster flags` said "no fault flags". `fleet.py` only tells Muster about the
*other* computers; this computer's mark stays in `cache/health.json`. A flag that is real has to show in `muster flags`.

- When this computer marks its own card (`health.record`, `marked`), set a Muster flag for it: `--for <kind>`,
  `--by workbench`, the same one-word reason `fleet.py` uses.
- Clear that flag after a restart and on `workbench health --clear`; if the owner clears it in Muster, forget the mark
  here too (`fleet.review` does both for other computers). Never touch a flag a person set.
- Muster not installed or the gateway down: keep the local mark and try again later, without blocking a start.
- Needs Muster first: it cannot yet hold a flag for a caller PC (Muster `TODO.md`, same branch name).
- Reword "marked as faulty in Muster" (`plan.py`, `errors.py`, `API.md`) so it is not claimed when the mark is only local,
  and say how to clear it (`workbench health --clear`, or restart).

## Compressing unused models (2026-12-26)

`workbench compress` / `recall` (`workbench/packed.py`) use SmartPack (its `append` branch, merged into `main` 2026-12-27); README has the commands. Built and tried on a Windows computer:

- SmartPack 95dc9a9 builds with MSVC and passes its self-test and `windowscheck.py` (symbolic links skipped: no rights). An `a` killed after 12 s left a good archive, and adding again worked.
- All 26 cached models packed one at a time and restored byte-identical: 66.3 to 58.3 GB. The 14 that save 10% or more: 22.5 GB, saving 5.0 GB, about 5 min to pack and 3 min to unpack them all. Quantized models mostly save 5-8%.
- "Best base" (`smartpack plan`): the one model of a related family stored whole, the others coded against it. Only F16 models can be coded that way, and the cache has no such family (the two Qwen2.5-VL quants share 0.2 GB), so each model is packed on its own.
- End to end in a throwaway copy: compress, `start sd15 --cpu` (unpacked by itself, 39 s to ready), an image made.
- Automatic since the owner asked (same day): `packed.trigger` after start/ensure/get/use/stop and the menu, once a day, 30 days unused, `compress --auto` to change. The owner does not want re-downloads: `remote.send_model` now unpacks and sends.
- Not tried: the real `D:` cache, Linux, another computer, an app start with compressed models, the menu (it does not say which models are compressed).
- SmartPack calls its format unfinished. Only catalog models are compressed, so a bad archive costs a download.

## Packing the whole catalog (2026-12-29)

96 files, every catalog model up to 100 GB: 837.3 GB to 723.2 GB of archives plus 36.2 GB of recovery data,
77.9 GB (9.3%) saved. Saved, recovery data counted: anima 32%, ace and krea2 26%, sdxl 24%, qwen-image 20%,
ltx25 19%; qwen, gemma, gpt, wan and flux 2-4%. qwen (11 files, 161 GB) took about 6 hours. So the owner decided
(2026-12-30) that very large models (over 100 GB) are not compressed; `compress <model>` still does one.

## Copy progress, awkward file names (2026-12-24)

- `sync.stream` replaces `scp -q`: the file goes through `ssh cat`, with a `Sending NAME: 37% (...)` line every 2 s (the calling program draws a bar from it). Names are quoted properly: an apostrophe (`80'sFusion...`) used to break the copy and drop the computer from `--spread`. Checked for real: 300 MB to another computer, hash matched.
- A named model started with your own `--model-file` no longer has its catalog model file sent or downloaded on the other machine (`install --own-model`, `catalog.files_needed`). Not yet tried for real.

## Trying another build before trusting it: `workbench tune` (2026-12-24)

`tune --build cuda` stages the CUDA build in `ImageGen/stable-diffusion.cpp-cuda`; `tune [--try=OPTIONS]` times every build and keeps a picture of each; `tune --use cuda|usual` switches (kept in `cache/backends.json`). `--on NODE` does it on a Muster computer, claimed meanwhile. `--on` is not yet tried for real; the rest ran on another computer (GTX 1070): 0.55 steps/s Vulkan with the calling program's options, 1.1 CUDA (512x512).
another project's live folder already holds the CUDA build and is marked to use it; that takes effect once the workbench that deploys to it has this code.
Also fixed: `cuda_host_flags` did not trim `g++ -dumpversion`, so CUDA 12.4 with g++ 14 failed at the link.

## Where we are: SD.Next against KoboldCpp

Deciding whether to keep either. Both are front ends (programs), not models. The owner asked
for a head-to-head. The guess so far (untested): SD.Next overlaps what is already here, and
KoboldCpp is only worth it for text (the later text pack).

Plan agreed:

1. Same SDXL model (RealVisXL), same three prompts, size, steps and seeds in both.
2. Try Z-Image in each.
3. Record seconds per picture, graphics card memory, free RAM.
4. The owner spends five minutes in each and says which they'd rather use.
5. List what each does that the other front ends don't.

Both are tried in `trial/` (not in git), not built into the workbench. Only a winner gets
added properly; a loser's folder is deleted with the owner's OK.

### Results (2026-12-13, after a restart)

1024x1024, same prompts and seeds; SDXL 25 steps, Z-Image Turbo 8. Seconds for pictures 1/2/3.

| | SDXL | card | Z-Image | card |
|---|---|---|---|---|
| SD.Next | 27 / 15 / 15 | 6.2 GB | 40 / 32 / 32 (4-bit SDNQ) | 7.2 GB |
| KoboldCpp, `--sdoffloadcpu` | 204 / 144 / 175 | 7.5 GB | failed (Q4 GGUF) | 7.1 GB |
| KoboldCpp, also `--sdtiledvae 0` | 210 / 204 / 151 | 7.6 GB | failed | 7.1 GB |
| Workbench `sd-server` | driver reset on picture 2 | | not run | |

- Z-Image in KoboldCpp: "cannot make enough memory available on Vulkan0" (needs 5.0 GB, budget
  4.5 GB), then "KCPP SD generate failed". No setting that fixes it has been looked for.
- KoboldCpp SDXL: sampling swings between 1.4 and 20 s a step. Likely the card overflowing
  into system memory (not proven). Without offload, before the restart: 76 / 67 / 130.
- Lowest free RAM stayed above 16 GB in every run.
- Pictures: `trial/pictures/` (SD.Next's `.png` files are really JPEGs). Card logs: `trial/card-*.csv`.

### Paused, needs the owner: driver reset

`ref.py` reset the driver again at 13:41:30, nine minutes after a restart (`ErrorDeviceLost`,
picture 2, step 9). Events 4101 also exist for 2026-10-17 and 18, so it may not be this project.
The KoboldCpp and SD.Next runs afterwards had no reset. Not retried. Ask before running it again.

### Owner's hands-on try

SD.Next "okay" but made blank textured walls; KoboldCpp worked (its launcher loads RealVisXL).
Cause of the walls: Illustrious-XL in SD.Next with the owner's long prompt (1270 characters).
Illustrious with a short prompt or the first sentence: fine. RealVisXL with the long prompt: fine.
Not known whether Illustrious also fails on it outside SD.Next (`trial/why2.py`, `trial/pictures/why_*`).

### Decision

SD.Next is not needed: Forge Neo does the long prompt with RealVisXL well
(`trial/pictures/why_forge_realvis_long.jpg`). `trial/sdnext` and its launcher were deleted with the owner's OK.
KoboldCpp: kept for chat, and added to the workbench (`workbench install koboldcpp`, not
committed). To do: start it from the menu on the graphics card, once the owner's trial window
(port 8250) is closed.

### Left to do

Nothing on this comparison. The driver reset above is still unexplained.

## Now: branch `text-pack`

Text models and OpenCode are committed. Since then: the 14B image-to-video setting, a fix for
uninstall, `tests/linux_check.py` (the Linux run; its model and program parts have never run),
`old/` deleted, and pictures moved to `Creations/Images/`. `trial/` was deleted, so the files
this note mentions there are gone. Not merged into `main`.

Next: the owner runs `tests/linux_check.py` on Linux, from a fresh clone, and brings back
`logs/linux-check-<date>/`.

## Linux run on server2 (RX570/580 8 GB, Mint 22.3), 2026-12-14

**Resolved (found 2026-12-17, written down 2026-12-21): the hang was the card's core clock.** The RX 580
(PCI id 1002:67df) drops off the PCIe bus at 1282 MHz and above under an image-generation load, and is
stable at 1239 MHz. The cap is a systemd service on server2, `gpu-clock-limit.service`, which runs
`/usr/local/sbin/gpu-clock-limit` (sets `power_dpm_force_performance_level` to manual and allows only the
`pp_dpm_sclk` levels up to 1239 MHz; memory and idle clocks stay automatic). It was active on the
2026-12-18 boot. The owner reports it passed many tests with the cap; those test logs are not in this
repository. A copy of the script and its service is now in `extras/linux/` (with install and removal steps);
a rebuilt machine would hang again until it is reinstalled from there. So the "card, its power or slot" doubt below is settled, and an RX 570/580 should not
be called unusable: a benchmark should record the clock in effect. The Windows PC's `ErrorDeviceLost`
(RTX 3070 Ti, 2026-12-13) is a different card and is still unexplained.

Logs: `E:\projects\logs.tar.gz`, `gpu-kernel.txt`. 8 failed of 56 steps. (The notes below are
the history from before the clock cap was known.)

- Passed: install of every model and program, uninstall and reinstall (so the uninstall fix works
  on Linux), unit tests, ComfyUI, A1111 (picture, on the processor), Fooocus.
- The first graphics job (Z-Image Turbo through stable-diffusion.cpp Vulkan, during sampling)
  hung the card: `ring comp_1.1.0 timeout`, `device lost from bus`, reset failed (-19). It stayed
  dead until a restart, so vision, text, video and KoboldCpp "failures" after it mean nothing.
- The same program on this Windows PC also lost the device (`ErrorDeviceLost`, 2026-12-13).
  Not proven related. The Vulkan probe chose flash attention and direct convolution ("auto: on").
- Fixed since: Forge stopped at "Press Enter" (its settings file lacked VERSION_UID); the InvokeAI
  check (its page is a small shell); the script now skips card tests after a hang and saves the
  kernel's graphics messages.
- To do: restart server2, then `python3 tests/linux_check.py --only gpuprobe`. It tries the
  image program with attention and direct convolution off, then each alone, then the default,
  small pictures, stopping at the first hang. Then music: `./workbench.sh setup music --install`.
- 2026-12-15 probe on server2: even the safest setting (attention off, direct convolution off,
  512x512) hung the card, 33 s after the request (`ring comp_1.2.0 timeout`, `device lost from bus`,
  reset failed). So those two settings are not the cause. Not yet known: the card, its power or
  slot, or the image program on Polaris/RADV (no fp16). The probe now starts with llama.cpp on the
  card, then the image program on the processor, and records link speed, power and temperature.
- New: `workbench start MODEL --extra "OPTIONS"` adds server options for one start.

## Next: more than one model at once (agreed 2026-12-13)

- A tool asks for a job (embedding, reranking, chat), not a model; the workbench picks what
  suits the computer.
- First step: helpers on the processor, one large model on the card. Sharing the card later
  (needs measured memory use). A tool stops only what it started; a server may be shared.
- When it works: add it to `tests/linux_check.py`, try it on the two-Quadro computer, then
  write `Implement.md` for AIs that build tools on the workbench.
- Other test computer: Linux with an AMD RX570.
- The Bible search moved to its own project, `..\BibleSearch`; return to it after this.

## RTX 3090 and CUDA (measured 2026-12-18, on `main`'s old shell packs)

Second machine, DriveTester: GeForce RTX 3090 24 GB (also drives the display), 15 GB RAM,
12 CPU threads, Debian 13, driver 550, CUDA 12.4 (Debian `nvidia-cuda-toolkit`). First
NVIDIA/CUDA use of anything here. Measured with the old `ImageGen`/`VideoGen`/`MusicGen`
scripts on `main`, not with this workbench, which has no CUDA build yet; the numbers should
carry over because the programs and pinned commits are the same. VRAMTest passed a 15-minute
soak on this card first.

- **A CUDA build needs g++-13 on Debian 13.** With the defaults the final link fails
  (`undefined reference to __cxa_call_terminate`): g++ 14 compiles the C++ parts but CUDA 12.4
  links g++ 13's libstdc++. Needs `sudo apt install nvidia-cuda-toolkit cmake g++-13`; a build
  took about 25 min. **Ported 2026-12-19:** `system_linux.cuda_host_flags` picks the newest g++
  the installed nvcc supports (12.0-12.3: 12, 12.4-12.7: 13, 12.8+: 14) and does nothing if `CC`,
  `CXX` or `CUDAHOSTCXX` is set. `install.build_program` uses it only when a catalog entry has
  `-DGGML_CUDA=ON`.
- **CUDA source builds (added 2026-12-19, never run).** On Linux with an NVIDIA card and `nvcc`,
  `system_linux.build_backend()` chooses CUDA (`WORKBENCH_BACKEND=cuda|vulkan` forces it; Windows
  is always Vulkan). Then `install.build_plan` compiles MusicGen (`cmake_cuda` in `music.toml`)
  and image and video (`[program.cuda]` in `image.toml` and `video.toml`) instead of
  downloading the Vulkan build. The latter is stable-diffusion.cpp at the same commit as the
  download (`da52b0f`), from pinned source zips of it and its submodules (cutlass is only for
  CUDA), and its web page is built with pinned Node 24.22.3 and pnpm 10.15.1 (as `main`'s
  `engines.sh` did). Image and video each compile their own copy (about 25 min each). A program
  that is already installed is kept; delete its folder to rebuild. **Untested:** only the
  catalog pins (hashes verified), the choice logic and unpacking were tried, on Windows. First
  real test: `workbench install image` on the RTX 3090 machine with `nvidia-cuda-toolkit`.
- Image, `qwen-image-21-full`, 1024x1024, 20 steps, CFG 6, `sd-cli`: **92-97 s per picture**
  (71-76 s sampling), peak 23.6 GB of the card, 68 C, 348 W. Fits on the card with no offload.
- Video, `wan22-14b-t2v-q8` with `lora-wan22-14b-t2v` (4-step speed LoRA), 832x480, 16 fps,
  CFG 3.5, 4 steps, `--mmap`, limited to 13 GB RAM and 2 GB swap:
  - 33 frames (2 s): 232-246 s, 23.3 GB of the card, 68 C.
  - 81 frames (5 s): 555-558 s, 23.7 GB, 76 C, 346 W. Near the card's limit; longer or larger
    clips probably need other settings.
  - The two 15.4 GB Q8 models load one at a time from the SSD (`--mmap`), so **15 GB of RAM was
    enough for Wan 14B**. A "64 GB" requirement applies to the LTX-2.5 bundles, not to Wan 14B.
- Quality: camera moves in prompts ("slow camera orbit") were followed poorly; the same prompt
  and seed at 33 and 81 frames gave different compositions. The speed LoRA's colours are very
  saturated.
- Music, `MODEL_TIER=best` (about 43 GB download), acestep.cpp built for CUDA in a few minutes,
  `ace-lm` then `ace-synth`, 4B BF16 songwriter, 90-second songs, mp3 320k, 13 GB RAM limit.
  First run of any tier above 8:
  - `xl-turbo` BF16, 8 steps: songwriter 26 s, audio 30 s.
  - `xl-sft` BF16, 50 steps, CFG 1, shift 1: songwriter 30 s, audio 39 s.
  - Peak 11.2 GB of the card, 67 C, 325 W. Faster than real time.
  - The songwriter wrote no lyrics for "a powerful choir", gave an "energetic" J-pop 81 BPM, and
    wrote Japanese lyrics in romaji. Files were checked for full length and level (mean -14 dB);
    nobody listened to them.

## Windows test (2026-12-19)

RTX 3070 Ti 8 GB (plus Intel UHD 770), 32 GB RAM, Windows 10, Visual Studio Build Tools, CMake and
Vulkan SDK present. Run from a clone on `D:` (at the owner's request, for speed; `cache/models` and
`cache/programs` were copied to `F:\backup\cache` as a backup). All 43 unit tests pass.

- **Music** (`ace-step-small`): `install` compiled acestep.cpp with Vulkan (MSVC) and downloaded the
  models; `start music` answers `/health` and `/props`.
  **Bug found and fixed:** on this card the songwriter (`/lm`) wrote nonsense captions ("1000 9000000..."),
  and 180 codes for a 15 s request instead of about 71. The same request on the CPU, with
  `GGML_VK_DISABLE_COOPMAT=1` and `GGML_VK_DISABLE_COOPMAT2=1` (both needed), or on the Intel GPU, was correct.
  `--no-fa`, `--clamp-fp16`, `--no-batch-cfg`, disabling only coopmat2, `GGML_VK_DISABLE_FUSION` all still
  gave nonsense. With the two switches the songwriter takes 6 s (CPU 15 s). Now set by `nvidia_env` in
  `catalogs/music.toml`, applied by `servers.card_env` when an NVIDIA card is used and not `--cpu`;
  verified by starting music through the workbench. Cause not investigated (NVIDIA's cooperative-matrix
  Vulkan path in ggml; driver 32.0.16.1742). The song/audio step (`/synth`) was not compared.
  Timings: 15 s request, songwriter 6 s; a 120 s song, songwriter 8 s, audio 18 s.
- **Image** (`sd15`, prebuilt Vulkan download): 512x512, 20 steps in 4 s; the picture is correct.
- **Image, more closely** (all through `workbench install` / `start`, then `POST /sdapi/v1/txt2img`;
  pictures looked at):
  - `sd15` same seed on the GPU and with `start --cpu`: same picture, PSNR 30.6 dB, correlation 0.987
    (small drift only). GPU 4 s, CPU 94 s. So image does not have the NVIDIA problem that music had.
  - `z-image-turbo` (recommended for this card), 1024x1024, 8 steps: 16 s cold, 12 s warm, 5.1 GB of the card.
    Picture matches the prompt well.
  - `sdxl` (RealVisXL), 1024x1024, 25 steps, CFG 6: 40 s cold, 20 s warm, 5.1 GB. A good portrait.
  - `flux2-klein` (4 steps): 6 s cold, 4 s warm, 4.5 GB. Good picture, but it wrote "OPEN CIAN LAF" for
    "OPEN LATE" (small Q4 model; text in pictures is weak).
- **Music, GPU against CPU audio** (same songwriter output and seed, 15 s): the latents and audio match
  (correlation 0.9998/0.9993 with the fix, 0.9988/0.9972 with NVIDIA's default settings), so only the
  songwriter was broken. The audio step took 4 s with default settings, 8 s with the fix, 26 s on the CPU.
- **Text** (`qwen3.5-4b`): `/v1/chat/completions` answers in 1 s; the model "thinks" first, so with a
  small `max_tokens` the answer is empty and the text is in `reasoning_content`.
- **Vision** (`qwen2.5-vl-7b`): described the lighthouse picture correctly in 2 s.
- **Video** (`wan21-1.3b`): `POST /sdcpp/v1/vid_gen`, 480x272, 17 frames, 20 steps, 24 s; the clip
  decodes to 17 frames and shows the paper boat asked for. The result is base64 in the job's
  `result.b64_json`.
- **Video, more closely** (script: start, `POST /sdcpp/v1/vid_gen` with the server's own defaults, poll, decode
  the clip, look at frames from the start to the end):
  - `wan22-5b` (recommended for this card), text to video, 832x480, 17 frames, 24 fps, 20 steps: 51 s. A clear
    paper boat with ripples and a reflection, steady across frames; the colours are bright and washed out.
    The "unrecognisable output" that `main`'s Linux notes recorded for this model did **not** reproduce here.
  - `wan22-5b`, image to video (`init_image` = base64 of a picture; the model is Wan 2.2 TI2V), 640x640,
    25 frames, 20 steps, start frame the `z-image-turbo` cat picture: 78 s. The start frame is kept (same cat,
    window, books) with gentle motion (rain streaks, lamp glow). Needs `--keep-free 0.6`, see below.
  - `hunyuan15` (needs `--keep-free 0.6` here too), 480x272, 17 frames, 24 fps, 20 steps: 33 s. Clear boat,
    shadow and ripples; a faint grid pattern in the water and a softer last frame.
  - **The RAM guard stopped the server twice** (both times "only 1.5 GB of RAM was free"): a CPU render
    of `wan21-1.3b`, and image to video with `wan22-5b`. Not a workbench bug: Firefox held about 11 GB on
    this 32 GB machine, and the server's working set climbed to 8.7 GB, so free RAM reached the 1.5 GB limit.
    With `--keep-free 0.6` the runs finished; the lowest free RAM seen was 1 GB. So video models above
    about 3 GB of weights can need a lower guard, or other programs closed, on a busy 32 GB computer.
  - A GPU against CPU comparison for video was skipped because of that (CPU `wan21-1.3b` runs about 35-40 s per step).
  - Not tested: the 14B and LTX models (too big for the card), LoRAs, end image, reference images, and chaining clips.
- `stop`, `status` and the `uninstall` preview behave (uninstall was not run with `--yes`).
- **Programs with their own web pages (all on the RTX 3070 Ti, 2026-12-19):** each was installed, started
  with `--keep-free 0.6` and given one picture through its own interface. All passed.
  - KoboldCpp: Vulkan, 33/33 layers on the card, `qwen3.5-4b` answered in 1.1 s.
  - ComfyUI: CUDA torch (cu130), found both checkpoints and the GGUF loader node;
    DreamShaper 512x512, 20 steps, 5 s, correct fox.
  - Forge Neo: `/sdapi/v1/txt2img`, 6.6 s, correct fox. A1111: 2.6 s, correct fox; it lists only the
    two `.safetensors` checkpoints (it cannot load GGUF).
  - InvokeAI 6.14.4: registered both checkpoints on its own, graph API txt2img 7 s, correct fox.
  - Fooocus 2.5.5: SDXL (RealVisXL), 1152x896, 18 s, correct fox. It is the RAM hog: loading takes
    about 13 GB, free RAM fell to 0.75 GB with Firefox open, so the default guard (1.5 GB) stops it
    while loading. It needed `--keep-free 0.2`; after loading it settled at about 8 GB free.
    Fooocus has no REST API, so it was driven through its Gradio page (button chain 65-68).
  - OpenCode v2.5.1: installs and runs (`--version`); the interactive agent was not used.
  - `workbench stop` removes the launcher and its child processes and frees the port. (Killing only
    the launcher's PID by hand leaves KoboldCpp's child running, so use `stop`.)
- **Not tested:** `--lan` and the firewall command, the bigger models, the programs' own GGUF
  workflows (Z-Image, Flux through ComfyUI), and CUDA (no nvcc here).
- Found along the way: Windows PowerShell shows a native program's stderr as an error even when it
  succeeds (the workbench prints "Starting ... ready" there); the workbench itself was fine.

## Reasoning service (built 2026-12-19)

Requested by the owner: a general-purpose reasoning capability that other programs call. The caller gives
the objective, context, input, criteria and output format; a text model reasons about it. Reference for
callers: `API.md`, section 9.

- `workbench start reason [--with MODEL]` (port 8083). `workbench/reason.py` is a small standard-library
  HTTP service. `servers.start` starts it as the one recorded server (kind `reason`); it starts the llama.cpp
  text server as its child on a free local port, so `workbench stop` ends both and `--lan` exposes only the
  service. `install reason` installs the recommended text model.
- `POST /reason` builds a prompt from the request (input is marked as data, not instructions), asks the model
  with the caller's JSON Schema (or the default analysis schema) enforced by llama.cpp, and returns
  `{ok, result|text, usage, ...}` or `{ok: false, error: {code, message}}`.
- **Finding that shaped it:** `qwen3.5-4b` with thinking on and no limit used all 8192 tokens thinking and
  never answered (72 s). llama.cpp's per-request `reasoning_budget_tokens` works (400 gave about 400 tokens
  of thinking, 1500 gave about 1500), so the service sends `thinking_budget` (default 2000). Thinking off is
  1 to 6 s but the model states conclusions without working the numbers.
- **Quality (Windows, RTX 3070 Ti):** the 4B got the printer sums right but, on a task with one slow clock, applied
  the correction to the wrong system. The 9B got that right (one slip in a side note). The recommended text
  model for this card is `qwen3.5-9b`; a bigger model reasons better, and callers should read `confidence`
  and `ambiguities`.
- Also tested live: a caller's own schema, plain-text output, an injected "reply PWNED" in the input (not
  followed, and flagged), input far over the context (`input_too_long`), three requests at once (served
  in turn), the error messages, and `--with`.
- 83 tests pass (`tests/test_reason.py`: prompt building, reply reading, the whole service against a pretend
  model server, and how `start reason` is put together). Not tried: `--lan`, `--cpu`, the Linux side,
  and models other than the two Qwen sizes.
- **Menu:** Run a model, then "Reasoning service" (listed once any text model is installed). It asks which
  installed text model to think with (default: the largest), then the usual network question, and prints
  where programs send tasks. Choosing another model while it runs asks before restarting. Install a model, then
  Text, now says that the reasoning service uses those models too. Driven through the real menu on Windows
  (start, decline a restart, stop); 12 tests in `tests/test_menu_reason.py`.
- Open: the 9B's download is about 5.7 GB; thinking budgets other than the default were tried only on the 4B.

## Rules the owner has set

- Never write to `D:` (FastStorage, NVMe RAID0). The project stays on `E:`.
- Don't stop a server you didn't start, and check `.\workbench status` before stopping.
  (A test script once stopped the owner's InvokeAI.)
- `--lan` on the private network is fine.
- Keep replies short and simple; small steps. "Front end" means the program, "model" the file.

## Also open

- Linux: vision, image and music have run. Video, the web front ends and uninstall have not.
- ComfyUI needs its own Z-Image file (the stable-diffusion.cpp one doesn't load).
- Later: CPU and GPU models at once (to-do), image-repair test (left to that project), a careful
  low-write `FastStorage` speed test only if asked.
- Muse Spark Open (Meta, 816B MoE, 42B active; added 2026-12-20, **never run**): four text models in
  `text.toml` (`muse-spark-open-q2-k` 306 GB, `-q4-k-s` 472 GB, `-q8-0` 874 GB, `-bf16` 1.64 TB), all from
  `ggml-org/Muse-Spark-Open-816B-A42B-GGUF`, each with the mmproj file (vision and audio in, text out).
  Open points to check on a big machine: (1) llama.cpp b13171 may be too old for the `muse-spark`
  architecture; (2) it always reasons (`reasoning_effort` low/medium/high/xhigh, default xhigh), so give it
  a reasoning budget; (3) sampling is `--temp 1.0 --top-p 1.0`, but Meta's card says top_k off and the GGUF
  says 64; (4) ram_mb/gpu_mb are guesses from file size (like GLM). Licence (Muse Model License, read from
  Meta's LICENSE.md): free use, but show "Built with Muse Spark Open" in any product UI; a separate
  agreement is needed only for a paid-scale API service (over US$20M revenue). Fine for personal use.

## Branch `MusterSupport` (started 2026-12-21; same branch name in Muster)

An experiment: a program on Windows uses a GPU on a Linux machine, claimed through Muster. Undo = delete the
three branches. Windows is only a Muster *caller* (it runs `muster` over ssh on a Linux node); its shim
lives in the Muster repository.

Order: 0 check the machines; 1 Windows as a Muster caller (`muster doctor`, `muster authorize`, first-run
`nodes.conf` prompt); 2 the workbench runs several servers at once, one card each, with `workbench ensure
KIND` and `workbench status --json` (the calling program now starts and stops servers itself and compares the model by
local path; it should only ask and use the URL it is given); 3 the workbench reads Muster's profiles and
its own per-card benchmarks and picks, asking when unsure; 4 remote start over ssh with an `ssh -L` tunnel,
hash-checked model copies and claim renewal; 5 the calling program switches over to `ensure`.

Machines (cluster list: kodan50/muster-cluster-mine): server1 = two Quadros (P4000 8 GB, M2000 4 GB,
driver 550, compute 6.1 and 5.2, so a CUDA 12 build); server2 = RX 580 with the clock cap above;
server3, server4 (a Debian PC) and node1/node2 have no usable GPU. Muster records facts (GPU
present, memory, driver); the workbench decides what a card is good for. Planned in Muster: fault flags
(`flag`/`unflag`), where a flagged GPU does not count for `--need-gpu` unless asked.

## MusterSupport step 2 done: several servers at once (2026-12-21)
`servers.py` now keeps a list: one server per kind (image, text, vision, reason...), each recorded with `cards` (positions in `system.graphics_cards()`), `card_names` and `port`. `servers.place()` gives a new server the largest free card (or `--card N`); a text model with `cards all` spreads over the free cards only; `--cpu` servers hold none; programs (koboldcpp, comfyui ...) are `exclusive` because they pick their own card. `engines.command(..., cards=[...])` names the Vulkan device for those cards (same-named cards are matched in listed order). New: `workbench ensure KIND...` (idempotent; undoes what it started if a later one fails), `start --card N`, `workbench cards` lists cards and who holds them, `status` shows the card names. A start that times out now stops only itself. Tests: `tests/test_placement.py` (pretend cards). NOT tried on real hardware yet: two servers on server1's M2000 + P4000, and `ensure` when the card choice matters for CUDA (only Vulkan device names are handled). Menu still assumes one server (it stops everything). Next: step 3 (probe Muster, per-card benchmark), step 4 (remote start + tunnel).

## MusterSupport step 2b: jobs and the planner (2026-12-21)
Callers (the calling program) name JOBS, not programs: `image`, `vision` (needs a picture as input), `text` (words only), `video`, `music`. `workbench/plan.py` is a pure function `plan(jobs, cards, running, models, swap)`; it is given cards as `[{name, mb, flagged}]`, so a remote machine's cards (from Muster's profile, with fault flags) can be fed to it unchanged. Rules: a running server that can do the job is reused (a vision server also serves `text`); otherwise each job gets the best-ranked installed model that fits a free card, choosing the layout that places the most jobs, then the earlier-named jobs first, then fewest servers stopped, then the better models (earlier jobs get the better ones); what cannot share a card is `deferred` (with the reason) and the result says `concurrent: false`, which tells the caller to work one job at a time. `workbench plan JOB...` only shows it; `ensure JOB...` starts what fits and reports `waiting`; `use JOB` stops another server only if the job needs its card (`swap`), never one that is asked for. Limits: one card per server (a text model is not split across cards by the planner), Vulkan device names only, benchmarks do not feed in yet, "ask the user when unclear" is not implemented (a tie is just decided), flagged cards are an input of `plan()` but nothing sets them yet. Tests: `tests/test_plan.py`.

## MusterSupport step 3 done: the workbench asks Muster and measures cards (2026-12-21)
- `workbench/cluster.py`: runs `muster list --json` and `muster profile NODES --json` (program found via $WORKBENCH_MUSTER, PATH, ~/muster/muster, or Muster's Windows install folder), turns each profile into a machine (cards = NVIDIA/AMD only, memory known and >= 2000 MB, `flagged` from Muster's fault flags; Intel/Matrox are ignored even if an old cached profile gives them a size), and plans the jobs on every machine with `plan.plan`. This computer is a machine too. A remote machine is planned with every model its RAM allows (they would be copied first: step 4); this computer only with what is installed. Ranking: most jobs placed, all at once, better models for the earlier jobs, measured speed, then online, local, Muster prio.
- `workbench where JOB...` prints the choice, every option, and a `question` when the best machine is switched off while an awake one does the jobs worse ("Wake X?"). Commands never ask; `workbench answer ID NODE` stores the reply in `cache/answers.json` (per set of jobs and machines) and the next `where` uses it. Real result on this cluster: image+vision -> server1 (M2000 + P4000, both at once); server2's RX 580 can only do one at a time.
- `workbench/bench.py` + `workbench bench`: for each free card, starts the smallest installed model of the kind on it, times a standard task (image: 512x512, 8 steps, steps/s; text and vision: 64 tokens, tokens/s; after a warm-up), stops it, and stores the score in `cache/benchmarks.json` BY CARD NAME (so a P4000 measured anywhere counts for every P4000). The planner uses it only to settle ties. The measuring code is tested with a fake server; the real run has NOT been tried (no model is installed on this PC).
- Not done: workbench does not yet flag a misbehaving card back to Muster; remote cached profiles of the two nodes are in the old format (they refresh when the nodes are next awake); no benchmark for video/music.
- Tests: tests/test_cluster.py. Next: step 4 (start on the chosen machine over ssh, ssh -L tunnel, model sync by hash, claim renewal).

## MusterSupport step 4: remote sessions (2026-12-21)
`workbench remote start JOB... [--on NODE] [--hours H]` (workbench/remote.py): picks the machine like `where` (never this computer; if the best machine is off and a slower one is on it stops with the question instead of waking), `muster wake` + `muster claim -j workbench-JOBS -t TTL` (job name without spaces: the Windows shim passes words), copies the code over ssh as a tar (Unix line endings, only when its hash changed; no downloads/models/outputs), runs `install MODEL` there for every planned model (it downloads them from the internet itself, nothing is copied from this PC), runs `ensure JOBS` there, then `ssh -N -L PORT:127.0.0.1:PORT` for each server's port so the SAME port works here (the calling program's hardcoded 127.0.0.1:8190 and :8081 keep working), and starts `workbench.keepalive`, which calls `muster renew` every third of the claim time. State is in `cache/remote.json`; any failure undoes everything started (`stop`: kill tunnels and keep-alive, `workbench stop` over there, `muster release`). `remote status` / `remote stop`. One session at a time; if a local server holds the port, the tunnel refuses.
Muster side added for this: `muster renew` (own live claim only; not revived after expiry; not another owner's) and `claim` now checks every name first (an unknown name used to leave the earlier machines claimed). Claims made from this PC are owned by the GATEWAY (user@server2), so renew/release must go through the same gateway: they do.
Tried for real (2026-12-21) on server1: code copy (and the skipped second copy), `cards` and `plan` over ssh, and a tunnel carrying a real HTTP request; see the end-to-end note below if one was added.
Not done: this PC's ssh key must be authorized on the machine (it is, for all six); the tunnel does not reconnect by itself if the network drops (`remote status` shows TUNNEL DOWN; stop and start again); the calling program does not call any of this yet (step 5); a model file of your own (--model-file, LoRAs) is not copied to the machine yet (needs the hash-cached sync).

### Step 4 tried for real on server1 (2026-12-21)
`workbench remote start image vision --on server1`: claimed it through Muster, copied the code, downloaded sd15 (2.1 GB) and qwen2.5-vl-7b (6 GB) THERE, started sd15 on the M2000 (card 0) and the vision model on the P4000 (card 1) side by side, forwarded 8190 and 8081 to this PC, and a real image generation and a vision chat worked through 127.0.0.1 (0.22 steps/s at 512x512 on the M2000 with sd15; 31.7 tokens/s for the 7B vision model on the P4000; stored in `cache/benchmarks.json`). `remote stop` left nothing behind (ports closed, claim released, servers gone, cards idle). `nvidia-smi` shows the vision server also holds a 3 MiB context on the OTHER card (llama.cpp opens every device); harmless.
Found on the way: on server1 the image program is compiled with CUDA when nvcc exists, and that build FAILS to link (`undefined reference to __cxa_call_terminate`: CUDA 12.4 with the g++ 13/14 mix, log in cache/b/build.log; a problem of the machine, older than this work). Remote commands therefore run with `WORKBENCH_BACKEND=vulkan` (prebuilt programs, and the only device naming the card choice understands) unless the variable is already set. A CUDA build of the image program is untried for card choice.
Your own files: `remote start ... --model-file PATH --lora-dir DIR --extra=--option` copies them once (workbench/sync.py: kept there by hash under cache/user-models/<hash>/ and cache/user-loras/, verified after copying, a hash cache so a big file is read once) and `ensure` over there gets the paths on that machine. `ensure` and `plan` also accept model names (sdxl, sd15): the name pins that model for its job.
The first start over there takes a long time (downloads); later ones only copy changed code.

## MusterSupport step 5 done: the calling program calls `workbench get` (2026-12-21)
`workbench get JOB|MODEL... [--model-file --lora-dir --extra=] [--local]` is the one call a program needs: it ranks this computer and the Muster machines for those jobs (a running local server counts), asks the user via a `question` only when the best machine is off, then runs `ensure --swap` here or `remote start/update` there, and prints the addresses; "impossible" is an error. Remote sessions are reused: a second `get` goes to the same machine (own files re-synced only if changed, a different checkpoint restarts only the image server there), `workbench stop [KIND]` and `status` know the session, plain `workbench stop` closes tunnels, stops the servers over there and releases the claim. The calling program uses it. Verified with the calling program's real Backend class against server1 (see the notes above). Fixed on the way: an empty LoRA folder was never created over there.
Open: the menu does not show remote sessions; the tunnel does not reconnect by itself; `get` with a machine that is off only asks (it cannot wake and wait inside the calling program's call without a long block: after `workbench answer`, the next `get` wakes it, which can take minutes); video/music go through the planner but only image and vision were tried remotely; the workbench's own CLAUDE.md still says never write to D: (stale on this computer); node1/node2 cached profiles are in the old format until they are next awake.

## MusterSupport, later on 2026-12-21: verified on real hardware
- The calling program's real `run_job`/`Backend` against server1: two generations (35 s for the first image server start, 72 s and 98 s per job incl. copying a 2.1 GB checkpoint), a mid-session checkpoint switch (dream -> dream2, a different hash, restarted only the image server there), then the vision model described the second picture through :8081. All stopped cleanly with `workbench stop`.
- Tunnels reopen by themselves: `remote.repair_tunnels()` runs from the keep-alive every 30 s (renewal still every third of the claim time). Killed a tunnel on purpose: the port was back in about 30 s with a new ssh process. A port that a local program took meanwhile is reported in the session's `tunnel_errors`, not stolen.
- Video and music remotely, side by side: `workbench get wan21-1.3b ace-step-small` on an open session evicted the image server, put video on the P4000 and music on the M2000 (downloads 12.8 GB there). A 480x272, 9-frame clip took 468 s (most of it the VAE decode, 384 s: slow, but it works), a 20 s jazz song 38 s (/lm) + 118 s (/synth) with the mp3 part present. `remote.update()` now runs `install` for models a later `get` needs, planned against what already runs over there.
- Swapping on the remote machine: `get vision` evicted video (both need the P4000), `get wan21-1.3b` evicted vision again, music untouched.
- The menu lists "RUNNING on NODE" jobs (with a note if a tunnel is down) and "Stop what is running" also ends the remote session and gives the computer back. Not looked at in a real terminal: only imported and covered by the existing menu tests.
- CLAUDE.md: the D: rule now has an exception for a desktop PC.
- A unit test once wrote a pretend session into the real cache/remote.json (the test class did not redirect it); fixed, and the file was deleted. If `workbench remote status` ever shows node "big" / target "u@h", that is the leftover: delete cache/remote.json.
- Still open: a best machine that is switched off (only the question flow, tested with pretend machines; server1 has wol=no, so there was nothing to wake for real); the music/video benchmarks; the tunnel needs this PC's ssh key on the machine; a text model is never split across cards by the planner.

## MusterSupport, 2026-12-21 evening: notebook, best fit, several computers
- **Shared notebook (Muster `notes add|list`, Muster README "The shared notebook"):** the workbench writes what it measures (task labels
  `image-512x512-8steps`, `vision-64tokens`, `text-64tokens`; value, unit, node, card, conditions, a sentence) and reads it back by
  "machine/card" (`bench.notebook()`; `bench.load()` merges it with cache/benchmarks.json by card name; the machine's own number wins).
  Text goes to Muster as `b64:` (the Windows shim splits on spaces). Without Muster everything still works from the local file.
- **First-use measurement** (`remote.measure_new`, in `get` and `remote start`; `WORKBENCH_NO_MEASURE=1` turns it off): the first time a card of a
  machine runs image/vision/text it times the standard task through the tunnel and writes it. Limit 420 s (a hung card must not hold
  up `get`). The card is named as Muster's profile names it (`cluster.profile_card`): the server reports just "AMD" for the RX 580.
- **Planner (`plan.plan`):** after jobs placed / first job / fewest evictions / model quality: a clearly faster card (measured, 1.3x, per job)
  wins; then fewer computers; then the tightest memory fit (a small model goes on the small card and leaves the big one free); then raw speed.
  Cards may carry `node` and `ram_mb`, so the cards of several computers can be planned in one go (`cluster.pool`).
- **Choosing computers (`cluster.assign`):** the best single computer, with "room to grow" as a tie-break (could image and vision also fit?),
  speeds only compared when every candidate has a measurement. A split over two computers happens only if it places more jobs, runs them
  all at once where one computer cannot, or is clearly faster (measured) on some job and not slower on another; a bigger model alone is not worth
  a second computer. A machine claimed by someone else, or whose card is flagged, is not a candidate.
- **Several sessions:** `cache/remote.json` is now `{"sessions": {computer: session}}` (the old one-session file is still read). `get` asks
  `assign`, then `remote.run_parts` starts or extends one session per computer; ports stay the same (8190 image, 8081 vision, one kind per
  port), so the second request of a two-step sequence (vision, then image) lands on the machine that fits both. `status`, `stop`, the
  keep-alive and the menu handle several. `get --json` has `where` ("a, b"), `servers` (each with `node`), `split`.
- **Verified for real:** server1 picked for image+vision; first-use numbers written (M2000 image 0.222 steps/s, P4000 vision 31.7 tokens/s);
  `get vision` then `get image` ended on the same machine; `where` shows the measured numbers it used; the calling program ran against it (2026-12-22).
- **NOT verified for real: a split over two computers.** The RX 580 in server2 crashed during a test (kernel: `amdgpu GPU Recovery Failed -19`,
  18:55) after I killed my own test process while it was generating, and needs a reboot (`sudo reboot` on server2; the owner runs it). It is
  flagged in Muster (f3388, gpu 1; server2's profile numbers the Intel graphics 0): after the reboot run `muster unflag server2 f3388`.
  The split is covered by unit tests with pretend machines only.
- Caveat: speeds are per card and job, not per model. On a bigger card the planner runs a bigger model, so "steps/s" of two cards are not always
  the same work (the RX 580 with z-image-turbo took about 8-12 s per step). The entry's `cond` says which model; comparing like with like is future work.
- Gap for the calling program: `workbench status --json` lists only the servers on THIS computer, with their log paths. For a server on another computer there is no
  log to read, so the calling program's "device lost" check cannot see a card lost over there. Report the remote server's log tail or a flag in `status --json`.

## MusterSupport, 2026-12-23: add-ons (`workbench addon`)
- Another program can ask for its own Python environment: a description file and a checksummed package list, installed into
  `Addons/<name>/` (`workbench/addons.py`, API.md section 6). The workbench does not need to know the program. `uninstall` removes them.
- **Verified on Windows:** MediaTriage's add-on (Python 3.12, nudenet, pillow) installed, and its `scan.py`, started with Python 3.15,
  ran in it. An interrupted install is not counted as installed, and running `add` again rebuilt it.
- **Not tried:** Linux; `addon remove` on a real add-on (unit test only); the menu has no add-on entry.

## `workbench update` (2026-12-23)
`workbench update [--check] [--branch NAME] [--status]`: brings the program up to date from its git repository, models and pictures untouched, no
questions. The installer records repo/branch/commit in `INSTALL.json`; a git checkout is fast-forwarded (refuses hand-edited program files); an
installed Windows copy is cloned (shallow) into `cache/update-src` and re-installed by a helper that starts after the command ends (it replaces the
running `workbench.cmd`); `--status` reads `cache/update-result.json`. New codes `no_source`, `update_failed`. Follows the branch it came from;
`--branch` overrides (the owner's copies currently follow MusterSupport). Linux installed copies are checkouts, so git handles them; other computers via
`muster sync --code`. Also fixed: the installer refused a folder that had `Addons` in it.
- fix proven by a real run of the installed copy (2026-12-23)
- the stale-download clean-up was made to work with read-only git files
- the helper must start with CREATE_NO_WINDOW, not DETACHED_PROCESS (PowerShell exits at once without a console)

### server2 RX 580 hung again on its own (2026-12-23)
- After the owner's reboot, `workbench remote start image --on server2` copied the program, started z-image-turbo (ready) and began the
  first-use measurement; it ran past the 420 s limit ("could not measure") and the kernel log (16:01) shows `amdgpu ring comp_1.2.0 timeout`,
  `GPU reset end with ret = -19`, `GPU Recovery Failed: -19`. This time nothing was killed by hand, so the earlier crash was not caused by that.
- Left behind: a `<defunct>` sd-server (pid 9267) that cannot be reaped while the card is wedged; load 2.7 with nothing running. Needs
  `sudo reboot` on server2 (the owner runs it). `remote stop` released the claim. No fault flag was written (the workbench did not
  flag the card; `muster flags` empty) and no notebook entry exists for the card.
- Consequence: only server1 (Quadro P4000, 0.132 steps/s) can generate pictures for now; a two-computer split is not possible until
  another GPU machine is usable or the RX 580 works with another backend/driver setting.

### server2 RX 580: everything except images works (2026-12-23, after a reboot)
- A third image attempt (after the owner's downclock) hung the card again (amdgpu `ring comp timeout`, `GPU Recovery Failed -19`). Muster flag
  `f6011` (gpu 1, `--for image`) was set. **The workbench ignores it**: `cluster.cards_of` only reads the per-card `flagged` boolean, and
  Muster leaves that False for a flag limited with `--for`; the profile's `flags` list (`{id, gpu, for[], reason}`) is not read. Open decision:
  DONE the same day: `cluster.cards_of` reads the profile's `flags` list into `flagged_for` (kinds) per card, `plan` skips a card only for those jobs.
- After the reboot, on the same card, with no kernel errors: text qwen3.5-9b 22.76 tokens/s, vision qwen2.5-vl-7b 29.91 tokens/s (both in the
  Muster notebook). Both are llama.cpp on Vulkan. Video (wan22-5b) uses the same sd-server as images, so it was NOT tried.
- Music (acestep.cpp) could not be tried: it is compiled on the machine and server2 lacks `glslc`, `libvulkan-dev`, `spirv-headers`
  (`workbench setup music --install` needs sudo; the owner runs it).

- Kind-limited flags are honored (2026-12-23): a card flagged `--for image` is skipped for image jobs only (`plan.plan`/`explain`; `cluster.cards_of`, `flagged_for`). `remote start image --on server2` now says no machine can run it (flag f6011) until it is cleared with `muster unflag`.

- Music works on server2's RX 580 (2026-12-23): after the owner allowed it, Muster's passwordless `sudo` on server2 (Linux Mint 22.3) was used to
  install `glslc libvulkan-dev spirv-headers` (apt, 4 packages, nothing else changed); `remote start music --on server2` then compiled acestep.cpp,
  downloaded ~13 GB of models and started the server. A 10 s instrumental: songwriter 9.1 s + audio 6.2 s, real MP3, no kernel errors. Written to the
  Muster notebook by hand (the workbench does not measure music). So on this card only the stable-diffusion engine (image, and video which uses the
  same sd-server) is untested/bad; text, vision and music work.

## Several image servers at once: the GWB side (2026-12-23)
- `workbench get image --spread [--max-computers N]` (`pool.get`, `remote.spread`): this computer's server first (so it has 8190), then one on every
  other awake, unclaimed, unflagged Muster machine that can run the job; each on its own port here (`remote._local_port`: the kind's usual port if
  free, else the next free one, never a port of another kind/app of the catalog). Tunnel records: `port` = here, `remote_port` = the computer's (only written
  when they differ); a server answered through such a tunnel has `url` = local and `remote_url` = the computer's own. `repair_tunnels` reopens with
  `local=`. Without `--spread` everything works as before (same port both ends; a taken port is still an error).
- A computer that fails to start is left out (stderr says why); asking again reuses sessions and tunnels. `measure_new` (first-use speed) runs once at the end.
- Tests: `tests/test_remote.py` (`SpreadImages`, 11), `tests/test_spread_get.py` (5), 270 pass. API.md has the new section.
- NOT done yet: The calling program does not use it (it sends pictures one at a time to 8190). Verified for real with ONE computer (`get image --spread --json` on server1: 8190, `spread: true`; asking again: same address, `already_running`; `remote stop` ended it). Not verified with two real computers (only server1 can make images
  today; server2's RX 580 is flagged for images). A job-balancing client (a worker per `servers` entry pulling from one queue) is the calling program's part.
- `workbench computers [--cards] [--json]` (`computers.py`): one look at every computer (state, who holds it, servers with both addresses and whether the tunnel is
  alive; cards and Muster flags with `--cards`). `workbench stop [KIND] --on NODE` / `--here` stop one computer's servers only. The calling program's Computers page uses these.

## Gateway down (2026-12-24)
On Windows, `muster` runs on the gateway over ssh. When that fails, `cluster.call` now says the gateway can't be reached, with ssh's reason, instead of a JSON parse error.

## Dropped cards are noticed and flagged (2026-12-24)

`health.py` (this computer's record), `watch.py` (now always beside a server, also with `--keep-free 0`; reads the server log),
`fleet.py` (brings other computers' alerts here through the keep-alive; sets and clears `by workbench` Muster flags). See API.md, "Dropped
graphics cards and crashed servers". `tests/test_health.py`; also tried with a stand-in process that printed `ErrorDeviceLost`.
NOT tried: a real card loss, a real `muster flag`, or the Linux side. A keep-alive already running keeps the old code until its session is
restarted. The log patterns are guesses from Vulkan/CUDA wording; if a card dies and nothing is recorded, look at the server log first.

## server5 RX 580: hang fixed by the clock cap (2026-12-26)

- The card (Sapphire, PCI id 1002:67df, 8 GB) dropped off the PCIe bus (`device lost from bus`, reset -19) under `sd-server` (2026-12-23 22:16,
  12-24 10:40) and `llama-server` (vision, 12-24 12:25). The cap was not installed on this computer. Whether it is the same card or computer as the
  "server2" of the notes above is not known: its system log never mentions that name.
- Kernel 6.17.0-29, Mesa RADV 25.2.8; neither was changed. Each step passed with no kernel errors (z-image-turbo Q4, 512x512, 4 steps):
  core/memory 300/300 MHz, 1215/300, 300/2000, 1215/2000 (5 pictures each); then with the cap, 5 pictures and 5 vision requests
  (Qwen2.5-VL 7B); then one hour alternating: 105 pictures and 105 vision requests, peak 155 W (the card's limit) and 79 C.
- Likely cause (not proven: no crash was provoked above the cap): core speeds above 1215 MHz (the card has 1257, 1300, 1366) are unstable.
- Installed from `extras/linux/` as `gpu-clock-limit.service` (enabled). Muster flags f3907 (image) and f2344 (vision) removed.
- Checked after a reboot: the service ran at boot. With no monitor connected the card then suspended when idle (its clock files read
  "busy"), so the script now keeps it powered (`power/control` = `on`) before setting the levels; reinstalled, one picture stayed at 1215 MHz
  or lower. Rebooted with the new script (2026-12-26 00:42): level `manual`, card powered; one picture and one vision request passed, at 1215 MHz or lower. Not tried: video (same program as pictures). Test logs are in `~/gputest-*` there.

## MusterSupport, 2026-12-27: add-ons fetch model files; triggerscan has no PyTorch

An add-on description can list `[[files]]` (huggingface.co only, data formats only, pinned revision and SHA-256, shown
before download; `--with GROUP`): API.md, `workbench/addons.py`. First user: `ModelScanner/triggerscan` (its README).
**Not tried:** Linux, a fresh clone, `--model anime` through the new tool, a graphics card other than the RTX 3070 Ti.

## Qwen4 35B on the 8 GB card (2026-12-27)

`qwen4-35b` (UD-IQ4_XS, 32 GB) added to text.toml. RTX 3070 Ti, i9-12900K, 32 GB RAM, Windows, llama.cpp b13171,
400-token answer after one warm-up, `cache_prompt` off, another download running. Writing tokens/s:
as GWB starts it 24.0 and 23.4; `--cpu-moe -ngl 999` 19.8; with `--moe-cache-mib 3000` 17.3, and with
`--moe-cache-cpu-share 0.8` too 20.2; `--n-cpu-moe` 35/33/31 22.8/24.3/25.4; `-t 8`/`-t 12` 24.2/25.2;
q8_0 KV cache 24.3. Nothing beat the default by enough to set it. One run each; combinations not tried.

`qwen4-35b` now has `--fit-target 2048`: with llama.cpp's usual 1 GB margin, a 23,700-token input failed with
`ErrorOutOfDeviceMemory`. With it, 23,656 / 53,288 / 94,531 tokens were read at context 32k / 64k / 128k
(134 / 230 / 469 s); short-answer writing speed 21.8 tok/s (24.0 before). `--slot-save-path` was tried too:
save and restore of 23,713 tokens (873 MB) took 0.6 s and 1.5 s, and the next question took 5.6 s instead of 98.5 s
after a restart. GWB does not use it yet.

## Sessions (2026-12-27, workbench/sessions.py; usage in API.md)

Tried with `qwen4-35b` and OpenCode: at 65536, the turn after a restart read 37 new tokens and took 9 s
(68-72 s without a session); save 14,688 tokens, 0.91 GB. At 32768 only about 3,700 tokens carried over, because
OpenCode sent a summary request after its answer. One 65536 run had the server disappear during both session
turns (no crash recorded, no watcher note, logs overwritten); the rerun was clean. Cause unknown.
Not tried: other models, the interactive OpenCode window, restore after a `--context` change through `agent`.

## Add-on model files in the model library (2026-12-29, branch compress-addon-files)

`addon add` now records each model file (`model_files` in `.installed`); `compress` treats them like catalog models, one
`addon-<name>.smpk` an add-on; `addon python` and `triggers` unpack them. Tried: 332 tests, and a real SmartPack round trip
on Windows without recovery data (no par2 there). Not tried: the trigger scan's real files (savings unmeasured), par2.

SmartPack is now bundled in `smartpack/` (see SOURCE.txt) and par2 is fetched on first run or first use (`compress --setup`).
Tried on Debian 13 (server4): tests, building the packer, the Linux par2, repair. Not tried: a whole install from
install-windows.ps1 or a first run of workbench.sh.

## Trigger test pictures on several computers, 2026-12-31

`triggers --images --on ...` now shares the drawing too (`workbench/triggerpaint.py`, `check_words.draw_words`).
Tried with stand-ins only (`tests/test_triggerpaint.py`, and a full `check_words.run` with fake servers): no real
picture has been drawn on another computer. The scan's own tests need numpy, so they are skipped outside its venv.
Not handled: a run killed from outside leaves the remote session until `workbench remote stop`.
