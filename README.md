# GenerativeWorkbench

Run AI generation on your own computer. Being rebuilt for Windows and Linux.

**So far:** image, video, music and vision models on Windows. On Linux, the vision, image and music
models have been run. The image programs with their own web pages have not been run on Linux.

## Use it (Windows)

In PowerShell, in this folder:

    .\workbench                  # the menu
    .\workbench install image    # download the model that suits this computer (about 6.7 GB)
    .\workbench start image      # start it and print its address
    .\workbench install vision   # a model that reads pictures (about 6 GB)
    .\workbench start vision     # http://127.0.0.1:8081, OpenAI-style /v1/chat/completions
    .\workbench install text     # a model to chat with (about 6 GB); also bible-assistant-4b, granite-4.2-8b
    .\workbench start text       # http://127.0.0.1:8082
    .\workbench start reason     # a reasoning service for other programs, http://127.0.0.1:8083 (see API.md);
                                 # in the menu: Run a model, then Reasoning service
    .\workbench install video    # a model that makes short clips
    .\workbench setup music --install   # once: the tools to compile the music program
    .\workbench install music    # ACE-Step (about 13 GB), then: start music
    .\workbench list             # every model, and which fit this computer
    .\workbench download-all     # everything, to back up (below)
    .\workbench install comfyui  # ComfyUI, using the models you installed (several GB)
    .\workbench start comfyui    # http://127.0.0.1:8210
    .\workbench start sdxl --model-file "C:\my models\a.safetensors" --lora-dir "C:\my models\loras"   # your own checkpoint and LoRAs; spaces are fine
    .\workbench install a1111    # Automatic1111, on http://127.0.0.1:8220
    .\workbench install forge    # also: fooocus (needs the sdxl model), invokeai
    .\workbench install koboldcpp                  # chat and story writing, on http://127.0.0.1:8250
    .\workbench start koboldcpp --file Instruct-2507   # a .gguf you have; the menu lists them
    .\workbench install opencode  # a coding agent that uses a text model on this computer
    .\workbench agent C:\my\project   # opens it there; with no folder, the one you are in
    .\workbench agent C:\my\project --model qwen4-35b   # with a model you choose (it must be installed)
    .\workbench agent C:\my\project --context 65536   # more working memory: more room, somewhat slower
    .\workbench agent C:\my\project --session myjob   # keeps what the model read, so a restart is quick (below)
    .\workbench session list     # saved sessions; 'session delete myjob' when the job is over
    .\workbench path on          # then 'workbench' works from any folder; 'path off' undoes it
    .\workbench addon list       # environments other programs asked for (see API.md)
    .\workbench triggers C:\loras\a.safetensors   # which words a LoRA reacts to (below)
    .\workbench status
    .\workbench shared on        # let big models spill from the card into RAM (slower)
    .\workbench cards all        # split text models across every graphics card (untested)
    .\workbench cards           # the cards, by number, and which server holds each
    .\workbench plan image vision    # where each JOB would run, without starting anything (jobs: image, vision, text, video, music)
    .\workbench ensure image text     # start what is not running, side by side, each on a card that fits it; what does not fit is reported
    .\workbench use vision            # a server for this job, stopping another if the card is needed
    .\workbench where image vision   # which computer should run these: this one, or one Muster knows (needs Muster); a question comes back if it is not clear
    .\workbench answer ID NODE       # answer that question; the answer is remembered
    .\workbench remote start image vision   # run them on the best computer Muster knows; they appear on THIS computer's own ports (8190, 8081)
    .\workbench remote status       # where it runs, whether the tunnels and the claim are alive
    .\workbench remote stop         # close the tunnels, stop the servers there, release the computer
    .\workbench bench                # time each free card (image: steps/s, text and vision: tokens/s); ties are then settled by speed
    .\workbench start vision --card 0 # pick the card yourself
    .\workbench ram              # RAM for keeping models loaded (InvokeAI); ram 16, or ram auto
    .\workbench setup music      # what compiling MusicGen needs; add --install to get it
                                 # (also: setup image / video, on Linux with CUDA)
    .\workbench start image --lan
    .\workbench allow-lan        # once, if the firewall blocks other computers (asks permission)
    .\workbench stop
    .\workbench uninstall        # shows what would go; add --yes to do it

A model this computer has already downloaded is sent to the other computer over your network, checked on arrival, rather than fetched from the internet again. What this computer lacks, or cannot send, the other one downloads itself.

If the account on the other computer may not use its graphics card, and `sudo` there asks no password (Muster's `setup-node.sh` can set that up), it is added to the `render` and `video` groups and the start carries on.

Double-clicking `workbench.cmd` also opens the menu. The first run downloads `uv` and
Python into `cache\`. Add `--json` to a command for output a program can read.

Servers of different kinds (image, vision, text, ...) run side by side when each can have a graphics card of its own; `workbench cards` shows who holds which. Two models of the same kind, or a second server on a one-card computer, wait until you stop the first (`workbench stop image`). Programs such as koboldcpp choose their own card, so they run alone. Each is stopped if less than 1.5 GB of RAM stays free, so that a model
that doesn't fit can't freeze the computer (`--keep-free GB`, 0 for off). Servers have **no password**. `--lan` makes one reachable from your whole network.

## Use it (Linux)

The same commands, with `./workbench.sh`. Needs `curl` and Ubuntu 24.04 or newer
(or Mint 22), with your graphics driver already working.

To let other computers connect, start with `--lan`, then run `./workbench.sh allow-lan`. This
handles the `ufw` firewall; without it, you are told which port to open.

### NVIDIA cards and CUDA (Linux)

Image, video and music programs use Vulkan, which works on every card, NVIDIA included. On
Linux with an NVIDIA card **and** `nvcc` already installed (Debian/Ubuntu: `sudo apt install
nvidia-cuda-toolkit`), the workbench compiles them with CUDA instead:

- **Image and video:** stable-diffusion.cpp is built from its pinned source, with its web page,
  instead of downloading the Vulkan build. It takes about 25 minutes for each of image and video.
- **Music:** acestep.cpp is built with CUDA instead of Vulkan.
- Needs `g++`, `cmake` and the CUDA toolkit. `./workbench.sh setup image --install` (or `video`,
  `music`) lists and installs what is missing. If your default `g++` is newer than your CUDA
  supports (Debian 13 has g++ 14 with CUDA 12.4), the newest older one is used; install it
  first, for example `sudo apt install g++-13`.
- `WORKBENCH_BACKEND=cuda` or `WORKBENCH_BACKEND=vulkan` forces a choice, for example
  `WORKBENCH_BACKEND=vulkan ./workbench.sh install image`.
- A program that is already installed is kept. To switch it, delete its folder
  (`ImageGen/stable-diffusion.cpp`, `VideoGen/stable-diffusion.cpp` or `MusicGen/acestep.cpp`)
  and install again. After a failed build, the log is `cache/b/build.log`.
- Windows always uses Vulkan. **Not yet tested:** these CUDA builds have not been run.

## Finding a LoRA's trigger words

    .\workbench triggers C:\loras\a.safetensors     # or a folder of them; in the menu: 8
    .\workbench triggers C:\loras --images          # also draws each word with the LoRA off and on (SD 1.5, slow)
    .\workbench triggers C:\loras --images --model anime
    .\workbench triggers C:\loras\a.safetensors --phrases             # also combine the best words into phrases
    .\workbench triggers C:\loras\a.safetensors --on all              # share the scan with other computers' cards

It lists the training tags and recorded triggers it finds, then the 20 dictionary words the LoRA reacts to most
(SD 1.5 and SDXL; add your own words in `ModelScanner/triggerscan/my_words.txt`). The words are suggestions to try,
not proof of a trigger. You can also drag a file onto `ModelScanner/triggerscan/find_triggers.bat`.

The first run shows what it needs and asks: about 2.9 GB (an SD 1.5 checkpoint and 10 public LoRAs to compare against);
pictures, the anime model and SDXL download more when first used. Downloads stay in `cache/`, so `uninstall` keeps
them. Other programs: `--json` (API.md). More: [ModelScanner/triggerscan/README.md](ModelScanner/triggerscan/README.md).

## Downloading everything, to back up

    .\workbench download-all                    # shows what is missing and its size; in the menu: 9
    .\workbench download-all --yes              # fetches it
    .\workbench download-all image music --yes  # only these kinds, or name models
    .\workbench download-all --max-model 0      # also the very large text models (several TB)

By default: every model up to 100 GB (about 0.8 TB), the programs, and the trigger-word scan. Models go into
`cache/` without being installed. It can be stopped and run again. Downloaded models count for the 30-day
compression below like any others.

## Model library: compressed archives with recovery data

    workbench compress                    what would be archived and deleted (nothing is changed)
    workbench compress --yes              do it
    workbench compress --yes --keep       archive everything, delete nothing
    workbench compress sd15 --yes         one model now; its copy is deleted however recently it was used
    workbench compress --folder E:\Library      keep the archives there (move existing ones there yourself)
    workbench recall sd15                 copy a model back without starting it

Each family of models (qwen, flux, wan ...) has one archive, `<family>.smpk`, with 5% recovery data
(`<family>.smpk*.par2`) beside it. The archive stays for good. When a model is wanted and its copy is not in
`cache/`, it is copied out and checked against its checksum. A copy not used for 30 days is deleted again;
nothing is deleted before the archive holding it has passed a full test.

- This also happens by itself: after a start or stop, at most once a day, a low-priority background run
  archives and deletes what has gone stale. `--auto 60` changes the number of days, `--auto off` stops it.
  A model counts as used when it is downloaded, started or unpacked. `cache/usage.log` lists what happened.
- Models over 100 GB (the very large text models) are not compressed: it takes many hours and saves very little.
  `workbench compress <model> --yes` does one anyway.
- A file that something else also links to (an older copy of this folder, say) is archived but not deleted,
  since deleting it would free nothing.
- **Recovery data repairs damage, not a lost drive.** Keep a second copy of the folder somewhere else.
  To repair: `python smartpack/smartpack repair <family>.smpk`, with its `.par2` files beside it.
- Adding to a family rewrites its recovery files, so copy them again if you keep them elsewhere.
- Which file is in which archive: `cache/library.json`, copied to `index.json` beside the archives.
- Only model files are archived, not the program downloads or Python packages.
- Model files that add-ons asked for (the trigger-word scan's, for one) are treated the same, one archive
  `addon-<name>.smpk` an add-on. They are unpacked, all of that add-on's, when its Python is asked for
  (`workbench addon python`, `workbench triggers`). `workbench compress triggerscan` and
  `workbench recall triggerscan` take an add-on's name. An add-on installed by an older version joins after
  `addon add` is run once more. After `addon remove`, what was archived stays in its archive.
- A program you start without the workbench does not see a deleted model.

SmartPack comes with the workbench (`smartpack/`). On its first run the workbench also downloads `par2`
(par2cmdline-turbo 1.5.0, about 0.7 MB, GPL-2.0, from its GitHub releases) for the recovery data, and on Linux
builds SmartPack's packer (needs g++). `workbench compress --setup` does this again. A SmartPack of your own
goes first: `WORKBENCH_SMARTPACK`, or one built in a `SmartPack` folder beside this one.

## Muster's root folder for a computer (Linux)

`muster store NODE /path/on/a/drive` names the one folder that programs using Muster keep their files in on that computer (it needs the
same Muster: `muster sync --code`). The workbench uses `GenerativeWorkbench` inside it.

- **prefer** (the default): the workbench stays in the home folder; the download cache, copied models and LoRAs, and the programs' model
  folders are moved to the root folder and linked. This happens before the next install or remote start there, or with
  `workbench storage --on NODE`, which also shows where things are. Nothing moves while a server is running, or back when the setting goes.
- **require** (`muster store NODE /path --require`): a remote start installs the whole workbench inside the root folder. This is a rule the
  workbench follows, not a permission: Muster cannot stop a program from writing elsewhere.

If the folder is not there (the drive is not mounted), the workbench flags the computer in Muster (`muster flags NODE`) and does not use
it; nothing is written to the system drive instead. The flag is cleared at the next look after the folder is back.

## What is where

| Path | What it is |
|---|---|
| `API.md` | For other programs: how to start a model server and what each one accepts |
| `workbench.cmd`, `install.ps1`, `workbench.sh` | Launchers. They only fetch `uv` and start the program |
| `workbench/__main__.py` | The commands |
| `workbench/menu.py` | The menu |
| `smartpack/` | A copy of SmartPack, which the model library uses |
| `workbench/catalog.py` | Reads the catalog, decides what fits this computer |
| `workbench/install.py` | Download, install, uninstall |
| `workbench/servers.py` | Start, status, stop |
| `workbench/reason.py` | The reasoning service: takes a task, asks the text model, returns a structured answer |
| `workbench/engines.py` | How a model server is started |
| `workbench/apps.py` | Programs with their own web page |
| `workbench/system_windows.py`, `system_linux.py` | What differs between the two: hardware and processes |
| `workbench/common.py` | Folder names, port |
| `catalogs/`, `locks/` | What can be installed, and exact Python package versions |
| `ModelScanner/triggerscan/` | The trigger-word scan; `workbench/triggers.py` runs it |
| `cache/` | Downloads. Survives uninstall |
| `Creations/Images/` | Pictures the web programs made, a folder for each. Survives uninstall |
| `ImageGen/data/` | Settings and databases of the web programs. Survives uninstall |
| `ImageGen/`, `VideoGen/`, `TextGen/` | Installed programs, models and logs |

## Licence

The scripts and documents in this repository are under the [MIT License](LICENSE). The
programs and models it downloads keep their own licences; the catalog lists them.

## Installing on Windows (and uninstalling)

Double-click `install-windows.cmd` (or run `setup\install-windows.ps1`). It asks where to install, because models are large:
it lists the free space of every drive, shows the plan, and asks again before it changes anything. It then copies the program
(about 1 MB) to that folder, adds `<folder>\bin` to your user PATH (`workbench` works in a new command prompt), adds a Start menu
shortcut with the icon, and lists the workbench in Settings > Apps. No administrator rights. Everything the workbench downloads
or makes lives inside that folder. Installing again into the same folder updates the program and keeps your models.

**Updating.** `workbench update` brings the program up to date from the git repository it was installed from (the installer records the
repository, branch and commit in `INSTALL.json`), following the same branch; `--branch NAME` follows another. `workbench update --check` only
looks. Models, pictures and settings are never touched, and nothing asks a question. The repository may be private: git uses your own
credentials (for example after `gh auth login`). A git checkout (Linux, or a developer's) is fast-forwarded and refuses if you edited program
files. An installed copy is downloaded and installed by a helper a few seconds after the command ends (it replaces `workbench.cmd`, which is
still running); `workbench update --status` tells how it ended. Other computers that Muster knows are updated with `muster sync --code`.

Uninstall from Settings > Apps, or `setup\install-windows.ps1 -Uninstall` in the installed folder. It removes the program, the PATH
entry, the shortcut and the Apps entry, and **asks** whether to also delete (1) the downloaded models, programs and caches and
(2) what you made (pictures, music, videos) and the settings. Whatever you keep stays in the folder. It refuses while a server is
running (`workbench stop` first). Scripts: `-InstallDir`, `-Apply`, `-NoPrompt`, `-Preview`, `-DeleteModels`, `-DeleteCreations`.

The icon is drawn by `setup/make-icon.py` (needs Pillow); `setup/workbench.ico` and `workbench.png` are the results.

## Trying a different build of the image program

```
workbench tune --build cuda     # make the CUDA build beside the usual one (Linux, NVIDIA, nvcc)
workbench tune                  # time both, keep a picture of each
workbench tune --use cuda       # switch (--use usual goes back)
```

Add `--on NODE` to do this on another computer that Muster knows.
