"""The menu. It only asks questions; the work is done by the same functions the commands use."""
import os

from . import agents, apps, catalog, install, ram, remote, servers, system, watch, triggers, download_all
from .common import Problem, say

GROUPS = ("General", "Programming", "Bible study")   # headings for text models

COLOR = {"recommended": "\033[97;1m", "fits": "\033[90m", "slower": "\033[93m", "too big": "\033[91m"}
RESET = "\033[0m"


def ask(question):
    say(question + " ", end="")
    return input().strip().lower()


def setup():
    """Check what is needed and offer to install it. Returns True if nothing is missing."""
    for what, package in system.missing_requirements():
        say(f"Missing: {what}")
        if package and ask(f"Install it with {system.INSTALLER} ({package})? [y/N]") == "y":
            system.install_package(package)
    left = system.missing_requirements()
    say("Everything needed is present." if not left else "Still missing: " + "; ".join(w for w, _ in left))
    return not left


def setup_build_tools():
    """Only for programs that have to be compiled, so it is asked for separately."""
    missing = system.missing_build_tools()
    if not missing:
        say("The tools to compile are present.")
        return
    say("To compile, still missing: " + "; ".join(what for what, _ in missing))
    if ask(f"Install now with {system.INSTALLER}? Several GB. [y/N]") == "y":
        for _, package in missing:
            system.install_package(package)
        left = system.missing_build_tools()
        say("All present." if not left else "Still missing: " + "; ".join(w for w, _ in left))


def offer_network(server):
    port = int(server["url"].rsplit(":", 1)[1])
    say(f"On your network: {server['lan_url']}")
    if system.manual_firewall(port):
        say(system.manual_firewall(port))
    elif system.lan_allowed(port) is False:
        say("The firewall may be blocking other computers.")
        if ask(f"Allow your private network? {system.PERMISSION}. [y/N]") == "y":
            say("Allowed." if system.allow_lan(port) else "The firewall was not changed.")


def hardware_line(hw):
    cards = ", ".join(f"{c['name']} ({c['memory_mb'] / 1024:.0f} GB)" for c in hw["cards"]) or "no graphics card found"
    return f"{cards}; {hw['ram_mb'] / 1024:.0f} GB RAM"


def choose_path():
    on = system.on_path()
    question = ("Remove 'workbench' from your PATH?" if on else
                "Add it to your PATH, so you can type 'workbench' in any folder? Only your account.")
    if ask(f"{question} [y/N]") == "y":
        system.set_on_path(not on)
        say("Done. Open a new terminal to see the change.")


def choose_kind(cat):
    kinds = list(cat["kinds"])
    say()
    for i, kind in enumerate(kinds, 1):
        say(f"  {i}) {cat['kinds'][kind]['title']}")
    say(f"  {len(kinds) + 1}) {FRONT_ENDS}")
    say(f"  {len(kinds) + 2}) {AGENTIC}")
    say(f"  {len(kinds) + 3}) The 'workbench' command in any folder: {'ON' if system.on_path() else 'off'}")
    answer = ask("Which kind? (0 = back)")
    if answer.isdigit() and 1 <= int(answer) <= len(kinds):
        choose_model(cat, kinds[int(answer) - 1])
    elif answer == str(len(kinds) + 1):
        choose_app(cat)
    elif answer == str(len(kinds) + 2):
        for name in cat["agents"]:
            offer_agent(cat, name)
    elif answer == str(len(kinds) + 3):
        choose_path()


def choose_app(cat):
    names = list(cat["apps"])
    for i, name in enumerate(names, 1):
        app = cat["apps"][name]
        say(f"  {i}) {app['title']:38} {'installed' if apps.installed(cat, name) else ''} {app['licence']}")
    answer = ask("Install which one? (0 = back)")
    if answer.isdigit() and 1 <= int(answer) <= len(names):
        name = names[int(answer) - 1]
        apps.install_app(cat, name)
        say("Installed. " + ("You choose a text model when you run it." if "pick" in cat["apps"][name]
                             else "It can use the image models you install."))


def choose_model(cat, kind):
    hw = catalog.hardware()
    fit = catalog.fits(cat, hw["gpu_mb"], hw["ram_mb"], hw["text_gpu_mb"])
    names = _by_group(cat, catalog.of_kind(cat, kind))
    default = next((i for i, n in enumerate(names, 1) if fit[n] == "recommended"), 0)
    say(f"\nThis computer: {hardware_line(hw)}")
    if kind == "text":
        say("The reasoning service uses these too (Run a model, then Reasoning service). Larger ones reason better.")
    group = None
    for i, name in enumerate(names, 1):
        m = cat["models"][name]
        if m.get("group") != group:
            group = m.get("group")
            say(f"\n {group}")
        state = "installed" if catalog.installed(cat, name) else f"{catalog.to_download(cat, name) / 1e9:.1f} GB to download"
        say(f"{COLOR[fit[name]]}  {i}) {m['title']:38} {fit[name]:12} {state}, {m['licence']}{RESET}")
    answer = ask(f"Install which one? [{default}] (0 = back)") or str(default)
    if not answer.isdigit() or not 1 <= int(answer) <= len(names):
        return
    name = names[int(answer) - 1]
    if install.build_plan(cat["kinds"][kind]["program"])[0] and not catalog.program_path(cat, kind).exists():
        setup_build_tools()
    if fit[name] == "too big" and ask("That is too big for this computer. Install anyway? [y/N]") != "y":
        return
    install.install(cat, name)
    say(f"Installed {name}.")
    offer_shared(cat, name)


def offer_shared(cat, name):
    if ram.lacks_shared(cat, name):
        say(f"Parts of this model are too big for the card. Shared graphics memory lets them run. {ram.SHARED_NOTE}")
        if ask("Turn it on? [y/N]") == "y":
            ram.set_shared(True)


def _by_group(cat, names):
    """Models with a heading, kept together; the others stay as they are."""
    return sorted(names, key=lambda n: GROUPS.index(cat["models"][n]["group"]) if "group" in cat["models"].get(n, {}) else 0)


FRONT_ENDS = "Front ends (their own web page)"


AGENTIC = "Agentic work (an assistant in your folder)"
REASONING = "Reasoning service (other programs send it tasks)"


def offer_agent(cat, name):
    """Install the agent if it is not there yet. Returns True if it is now."""
    if not agents.installed(cat, name):
        if ask(f"Install {cat['agents'][name]['title']}? About 140 MB. [y/N]") != "y":
            return False
        agents.install_agent(cat, name)
        say("Installed.")
    return True


def choose_folder(cat, name):
    """Which folder the agent works in. Returns it, or None for back."""
    recent = agents.recent(cat, name)
    say("\nWhich folder should it work in?")
    for i, path in enumerate(recent, 1):
        say(f"  {i}) {path}")
    browse = "b = browse, " if system.can_pick_folder() else ""
    answer = input(f"{browse}a number, or type or paste a path{' [1]' if recent else ''} (0 = back) ").strip().strip('"')
    if answer == "0" or (not answer and not recent):
        return None
    if answer.lower() == "b" and system.can_pick_folder():
        return system.pick_folder()
    if not answer:
        return recent[0]
    if answer.isdigit() and 1 <= int(answer) <= len(recent):
        return recent[int(answer) - 1]
    return answer


def run_agent(cat, name):
    if not offer_agent(cat, name):
        return
    have = agents.models(cat)
    if not have:
        say("It needs a text model first: Install a model, then Text.")
        return
    where = choose_folder(cat, name)
    if not where:
        return
    say("\nWhich model should it use?")
    for i, model in enumerate(have, 1):
        say(f"  {i}) {cat['models'][model]['title']}")
    answer = ask("Choose: [1] (0 = back)") or "1"
    if not answer.isdigit() or not 1 <= int(answer) <= len(have):
        return
    model = have[int(answer) - 1]
    current = servers.running()
    if current and (current[0]["model"] != model or current[0].get("context", 0) < cat["agents"][name]["context"]):
        if ask(f"{current[0]['model']} is running. Stop it and start {model} for the agent? [Y/n]") not in ("", "y"):
            return
        servers.stop()
    agents.open_in(cat, name, where, model)
    say(f"{cat['agents'][name]['title']} is open in {where}. It asks before it changes files or runs commands.\n"
        "The model stays loaded after you close its window: use 'Stop what is running' when you are done.")


def installed_by_type(cat):
    """[(category, [(subheading, installed names)])]: each type's models, then all the front ends."""
    categories, front_ends = [], []
    for kind, settings in cat["kinds"].items():
        names = _by_group(cat, [n for n in catalog.of_kind(cat, kind) if catalog.installed(cat, n)])
        if names:
            groups = {}
            for name in names:
                groups.setdefault(cat["models"][name].get("group"), []).append(name)
            categories.append((settings["title"], list(groups.items())))
        programs = [n for n, a in cat["apps"].items()
                    if a["folder"] == settings["folder"] and a.get("kind", kind) == kind and apps.installed(cat, n)]
        if programs:
            front_ends.append((settings["title"].split(" (")[0], programs))
    if front_ends:
        categories.append((FRONT_ENDS, front_ends))
    if any(catalog.installed(cat, n) for n in catalog.of_kind(cat, "text")):
        categories.append((REASONING, [(None, ["reason"])]))
    if cat["agents"]:   # listed even before it is installed; choosing it offers to
        categories.append((AGENTIC, [(None, list(cat["agents"]))]))
    return categories


def choose_ram():
    total = ram.total_gb()
    options = ram.presets(total)
    now = ram.chosen()
    say(f"\nThis computer has {total} GB of RAM. How much may a front end use to keep models loaded?"
        "\nMore means less waiting for a model to be read from the drive again.")
    if now is not ram.UNSET:
        say(f"Now: {'the front end decides' if now is None else f'{now} GB'}")
    for i, (gb, text) in enumerate(options, 1):
        say(f"  {i}) {'-' if gb is None else f'{gb} GB':6} {text}")
    custom = len(options) + 1
    say(f"  {custom}) custom amount")
    answer = ask("Choose: [1] (0 = back)") or "1"
    if answer == str(custom):
        typed = ask("How many GB?")
        if not typed.isdigit():
            raise Problem("that is not a whole number of GB.")
        ram.choose(ram.check(int(typed), total))
    elif answer.isdigit() and 1 <= int(answer) <= len(options):
        ram.choose(options[int(answer) - 1][0])
    else:
        return
    say("Saved. It applies the next time the front end starts.")


def choose_file(cat, name):
    """Which model to start a program with. Returns its file name, or None for back."""
    found = apps.models_for(cat, name)
    if not found:
        apps.pick_file(cat, name)   # says how to get one
    say("\nWhich model? To change it later, stop and run it again.")
    for i, file in enumerate(found, 1):
        say(f"  {i}) {file.name:48} {file.stat().st_size / 1e9:5.1f} GB")
    answer = ask("Choose: [1] (0 = back)") or "1"
    if answer.isdigit() and 1 <= int(answer) <= len(found):
        return found[int(answer) - 1].name
    return None


def title_of(cat, name):
    if name == "reason":
        return "Reasoning service, on a text model you choose"
    return (cat["models"].get(name) or cat["apps"].get(name) or cat["agents"][name])["title"]


def label(server):
    """What a running server is called: the reasoning service says which model it thinks with."""
    return server["model"] + (f" ({server['backend_model']})" if "backend_model" in server else "")


def choose_reasoning_model(cat):
    """The text model the reasoning service thinks with. Returns its name, or None for back."""
    have = [n for n in catalog.of_kind(cat, "text") if catalog.installed(cat, n)]   # smallest first
    if len(have) == 1:
        return have[0]
    say("\nWhich text model should it think with? Larger ones reason better but are slower.")
    for i, name in enumerate(have, 1):
        say(f"  {i}) {cat['models'][name]['title']}")
    answer = ask(f"Which one? [{len(have)}] (0 = back)") or str(len(have))
    if answer.isdigit() and 1 <= int(answer) <= len(have):
        return have[int(answer) - 1]
    return None


def choose_installed(cat):
    """Ask for a category, then for one of the things in it. Returns its name, or None for back."""
    categories = installed_by_type(cat)
    if not categories:
        say("Nothing is installed yet.")
        return None
    while True:
        say()
        for i, (title, groups) in enumerate(categories, 1):
            say(f"  {i}) {title:45} {sum(len(names) for _, names in groups)}")
        answer = ask("Which kind? (0 = back)")
        if not answer.isdigit() or not 1 <= int(answer) <= len(categories):
            return None
        title, groups = categories[int(answer) - 1]
        say(f"\n {title}")
        have = []
        for group, names in groups:
            if group:
                say(f"   {group}")
            for name in names:
                have.append(name)
                say(f"  {len(have)}) {title_of(cat, name)}")
        answer = ask("Run which one? [1] (0 = back)") or "1"
        if answer.isdigit() and 1 <= int(answer) <= len(have):
            return have[int(answer) - 1]


def run_model(cat):
    name = choose_installed(cat)
    if name in cat["agents"]:
        run_agent(cat, name)
    elif name:
        current = servers.running()
        use = choose_reasoning_model(cat) if name == "reason" else None
        if name == "reason" and not use:
            return
        same = bool(current) and current[0]["model"] == name and current[0].get("backend_model") == use
        replace = False
        if current and not same:
            replace = ask(f"{label(current[0])} is running. Stop it and start {label({'model': name, 'backend_model': use}) if use else name}? [Y/n]") in ("", "y")
            if not replace:
                return
        elif same and "pick" in cat["apps"].get(name, {}):
            replace = ask(f"{name} is running with {current[0].get('file')}. Restart it, to choose the model again? [y/N]") == "y"
        if "ram_env" in cat["apps"].get(name, {}) and ram.chosen() is ram.UNSET:
            choose_ram()
        offer_shared(cat, use or name)
        file = None
        if "pick" in cat["apps"].get(name, {}) and (replace or not current):
            file = choose_file(cat, name)
            if not file:
                return
        lan = ask("Let other computers on your network use it? There is no password. [y/N]") == "y"
        if replace:   # only now, so that going back above leaves it running
            servers.stop()
        server, already = servers.start(cat, name, lan=lan, file=file, use=use)
        where = (f"Programs send tasks to {server['url']}/reason (see API.md)" if name == "reason"
                 else f"Open in your browser: {server['url']}")
        say(f"{'Already running' if already else 'Running'}. {where}")
        if server["lan"]:
            offer_network(server)


def remove(cat):
    doomed, only_copy = install.uninstall_plan(cat)
    if not doomed:
        say("Nothing to remove.")
        return
    say("To be removed (downloads stay in cache\\, what you made and your settings stay):")
    for p in doomed:
        say(f"  {p}")
    for f in only_copy:
        say(f"  {f.name} has no other copy and will be moved to cache\\custom\\ first")
    if ask("Type yes to remove:") == "yes":
        install.uninstall(cat)
        say("Removed.")


def find_triggers():
    path = ask("LoRA file or folder (you can drag it here):").strip().strip("'\"")
    if not path:
        return
    if not os.path.exists(path):
        say(f"{path} is not there.")
        return
    images = ask("Also draw comparison pictures? Much slower, SD 1.5 only. [y/N]").lower() == "y"
    say(triggers.run([path], images=images)[1])


def everything(cat):
    data, text = download_all.run(cat)
    say(text.replace("Run again with --yes to do it. It can be stopped and run again.", "It can be stopped and continued."))
    if not data["done"] and ask("Download it all? [y/N]").lower() == "y":
        say(download_all.run(cat, yes=True)[1])


def main():
    os.system("")   # turns on colour codes in the Windows console
    cat = catalog.load()
    while True:
        try:
            say()
            current = servers.running()
            for s in current:
                say(f"RUNNING: {label(s)} at {s['url']}")
            session = remote.status()
            if session:   # jobs running on another computer (workbench remote / get); their ports are forwarded here
                for s in session["servers"]:
                    port = s["url"].rsplit(":", 1)[1]
                    down = "" if session["tunnels_alive"].get(port, True) else "  (connection down; it is reopened automatically)"
                    say(f"RUNNING on {session['node']}: {s.get('job', s.get('kind'))} at {s['url']}{down}")
            if not current and not session and watch.NOTE.exists():
                say(watch.NOTE.read_text(encoding="utf-8"))
            say("  1) Install a model\n  2) Run a model\n  3) Stop what is running\n"
                "  4) Check setup\n  5) Uninstall\n  6) RAM for keeping models loaded"
                + (f"\n  7) Shared graphics memory: {'ON' if ram.shared() else 'off'}. {ram.SHARED_NOTE}"
                   if system.graphics_cards() else "")
                + "\n  8) Find a LoRA's trigger words\n  9) Download everything, to back up\n  0) Quit")
            choice = ask("Choose:")
            if choice == "0":
                return 0
            elif choice == "1":
                if setup():
                    choose_kind(cat)
            elif choice == "2":
                run_model(cat)
            elif choice == "3":
                ended = remote.stop()   # a session on another computer: close the tunnels, stop its servers, give the computer back
                stopped = servers.stop()
                say(f"Stopped{' (and released ' + ended['node'] + ')' if ended else ''}." if stopped or ended else "Nothing was running.")
            elif choice == "4":
                setup()
                setup_build_tools()
                say(f"This computer: {hardware_line(catalog.hardware())}")
            elif choice == "6":
                choose_ram()
            elif choice == "8":
                find_triggers()
            elif choice == "9":
                everything(cat)
            elif choice == "7" and system.graphics_cards():
                ram.set_shared(not ram.shared())
                say(f"Shared graphics memory is now {'ON' if ram.shared() else 'off'}. It applies to models started from now on.")
            elif choice == "5":
                if servers.running():
                    say("Stop the server first.")
                else:
                    remove(cat)
        except Problem as problem:
            say(str(problem))
        except (EOFError, KeyboardInterrupt):
            say()
            return 0
