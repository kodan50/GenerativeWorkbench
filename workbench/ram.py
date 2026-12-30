"""How much RAM a front end may use to keep models loaded. Chosen once per computer.

Keeping a model in RAM saves reading it from the drive again. The choice is saved in
settings.json beside the launchers, which is not part of the repository.
"""
import json

from . import system
from .common import ROOT, Problem

SETTINGS = ROOT / "settings.json"
KEY = "model_ram_gb"
RESERVE = 6   # GB left for the operating system and the front end itself
UNSET = object()   # never chosen


def total_gb():
    return round(system.ram_mb() / 1024)   # 32 GB of RAM reports a little less


def presets(total):
    """[(GB or None for the front end's own choice, description)], the suggestion first.

    Its own choice is suggested: on a 32 GB computer, keeping 16 GB loaded instead of 5
    saved only a second or two a picture, because the system keeps recently read files in
    RAM anyway, and it left 6 GB less free."""
    most = total - RESERVE
    half = min(total // 2, most)
    offered = [(None, "let the front end decide (suggested)")]
    if most >= 2:
        offered.append((half, "half of your RAM, if you often switch between large models"))
        if 2 <= total // 4 < half:
            offered.append((total // 4, "a quarter"))
        if most > total // 2 + 2:
            offered.append((most, f"all but {RESERVE} GB, if this computer does nothing else"))
    return offered


def check(gb, total):
    if not 1 <= gb <= total - 2:
        raise Problem(f"choose between 1 and {total - 2} GB; this computer has {total} GB of RAM.")
    return gb


def _read():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def chosen():
    """GB, None for the front end's own choice, or UNSET."""
    return _read().get(KEY, UNSET)


def choose(gb):
    SETTINGS.write_text(json.dumps({**_read(), KEY: gb}, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- shared graphics memory
# Lets a model that is too big for the card spill into ordinary RAM. It is for the programs
# the workbench runs itself (all built on ggml); front ends with their own page manage this.
SHARED_KEY = "shared_graphics_memory"
SHARED_NOTE = "May be slower, but may allow larger models."


def shared():
    return bool(_read().get(SHARED_KEY))


def set_shared(on):
    SETTINGS.write_text(json.dumps({**_read(), SHARED_KEY: bool(on)}, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- several graphics cards
# Splits a text model's layers across every card. Gives more room, not necessarily more speed.
ALL_CARDS_KEY = "all_graphics_cards"


def all_cards():
    return bool(_read().get(ALL_CARDS_KEY))


def set_all_cards(on):
    SETTINGS.write_text(json.dumps({**_read(), ALL_CARDS_KEY: bool(on)}, indent=2), encoding="utf-8")


def lacks_shared(cat, name):
    """True if this model is on this computer only with shared graphics memory, which is off."""
    model = cat["models"].get(name, {})
    if not model.get("needs_shared") or shared():
        return False
    cards = system.graphics_cards()
    return bool(cards) and max(m for _, m in cards) * 1.05 < model["gpu_mb"]


def shared_env():
    """What to add to a server's environment. The program only looks for the name being there."""
    return {"GGML_VK_ALLOW_SYSMEM_FALLBACK": "1"} if shared() else {}
