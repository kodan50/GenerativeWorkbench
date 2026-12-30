#!/usr/bin/env python3
"""Runs the workbench on a Linux computer from start to finish and logs what happened.

    python3 tests/linux_check.py                  everything (tens of GB of downloads, hours)
    python3 tests/linux_check.py --only text      some sections; --help lists them
    python3 tests/linux_check.py --keep           do not uninstall at the end

A full run ends by UNINSTALLING everything in this folder (downloads and your pictures stay),
then reinstalling one model. A failed step is recorded and the run goes on. It never uses sudo, leaves settings as they were and
opens nothing to the network. Results: logs/linux-check-<date>/report.log, plus what was made.
"""
import argparse
import base64
import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH = [str(ROOT / ("workbench.cmd" if os.name == "nt" else "workbench.sh"))]
OUT = ROOT / "logs" / f"linux-check-{datetime.datetime.now():%Y%m%d-%H%M%S}"
HOUR = 3600
APPS = ["comfyui", "a1111", "forge", "fooocus", "invokeai", "koboldcpp"]
SECTIONS = ["info", "unit", "setup", "image", "vision", "text", "cards", "video", "music", *APPS, "agent", "uninstall"]
EXTRA_SECTIONS = ["gpuprobe"]   # only when asked for with --only
wedged = []   # set when a model server stopped answering: the graphics card has probably hung

results = []   # (PASS / FAIL / SKIP, step, seconds, note)


def log(text=""):
    print(text, flush=True)
    with open(OUT / "report.log", "a", encoding="utf-8") as f:
        f.write(text + "\n")


def run(command, timeout=600):
    """Run a command, copying what it prints into the report. Returns its standard output."""
    log("$ " + " ".join(Path(command[0]).name if i == 0 else str(c) for i, c in enumerate(command)))
    capture = OUT / "last-command.txt"
    with open(capture, "w+", encoding="utf-8", errors="replace") as out:
        try:
            done = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=out, text=True, errors="replace", timeout=timeout)
        finally:
            out.seek(0)
            noise = out.read().splitlines()
            log("\n".join(noise[-40:]))
    log(done.stdout.rstrip()[-6000:])
    if done.returncode:
        raise RuntimeError(f"exit code {done.returncode}: {(noise or done.stdout.splitlines() or [''])[-1]}")
    return done.stdout


def workbench(*words, timeout=600):
    return run([*WORKBENCH, *words], timeout)


def step(name, work):
    """Returns True if it worked."""
    log(f"\n===== {name}  ({datetime.datetime.now():%H:%M:%S})")
    start = time.time()
    try:
        note, state = work() or "", "PASS"
    except Exception as error:
        note, state = str(error).strip()[:300], "FAIL"
        log(traceback.format_exc()[-2000:])
    seconds = time.time() - start
    results.append((state, name, seconds, note))
    log(f"----- {state} {name}  {seconds:.0f} s  {note}")
    return state == "PASS"


def skip(name, why):
    results.append(("SKIP", name, 0, why))
    log(f"\n----- SKIP {name}: {why}")


# ---------------------------------------------------------------- talking to the servers
def http(url, body=None, timeout=1800):
    request = urllib.request.Request(url, data=body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return reply.read()


def save(name, data):
    if len(data) < 1000:
        raise RuntimeError(f"{name} is only {len(data)} bytes")
    (OUT / name).write_bytes(data)
    return f"saved {name}, {len(data) // 1024} KB"


def picture(url, name="image.png", size="768x768", wait=1800):
    reply = json.loads(http(url + "/v1/images/generations",
                            {"prompt": "a lighthouse on a rocky coast at sunset", "size": size}, timeout=wait))
    return save(name, base64.b64decode(reply["data"][0]["b64_json"]))


def webui_picture(url, name):
    reply = json.loads(http(url + "/sdapi/v1/txt2img",
                            {"prompt": "a lighthouse on a rocky coast", "steps": 15, "width": 512, "height": 512}))
    return save(name, base64.b64decode(reply["images"][0].split(",")[-1]))


def chat(url, content, limit=300):
    reply = json.loads(http(url + "/v1/chat/completions",
                            {"messages": [{"role": "user", "content": content}], "max_tokens": limit,
                             "chat_template_kwargs": {"enable_thinking": False}}))
    message = reply["choices"][0]["message"]
    text = (message.get("content") or "").strip()
    log("answer: " + (text or json.dumps(message))[:1500])
    if not text:
        raise RuntimeError("empty answer")
    return text.replace("\n", " ")[:120]


def vision(url):
    source = OUT / "image.png"
    if not source.exists():
        raise RuntimeError("needs the picture from the image section; run --only image,vision")
    data = "data:image/png;base64," + base64.b64encode(source.read_bytes()).decode()
    return chat(url, [{"type": "text", "text": "Describe this picture in one sentence."},
                      {"type": "image_url", "image_url": {"url": data}}])


def video(url, start_picture=False):
    body = {"prompt": "waves rolling, slow camera push in", "video_frames": 17, "output_format": "webm", "seed": 42}
    if start_picture:
        body["init_image"] = base64.b64encode((OUT / "image.png").read_bytes()).decode()
    job = json.loads(http(url + "/sdcpp/v1/vid_gen", body))
    deadline = time.time() + HOUR
    while time.time() < deadline:
        time.sleep(5)
        state = json.loads(http(f"{url}/sdcpp/v1/jobs/{job['id']}", timeout=120))
        if state["status"] == "completed":
            return save("video-from-picture.webm" if start_picture else "video.webm",
                        base64.b64decode(state["result"]["b64_json"]))
        if state["status"] in ("failed", "cancelled"):
            raise RuntimeError(f"{state['status']}: {state.get('error')}")
    raise RuntimeError("not finished after an hour")


def music(url):
    def job(path, body):
        number = json.loads(http(url + path, body))["id"]
        deadline = time.time() + HOUR
        while time.time() < deadline:
            time.sleep(5)
            status = json.loads(http(f"{url}/job?id={number}", timeout=120))["status"]
            if status == "done":
                return http(f"{url}/job?id={number}&result=1")
            if status not in ("queued", "pending", "running"):
                raise RuntimeError(f"{path} job: {status}")
        raise RuntimeError(f"{path} not finished after an hour")

    written = job("/lm", {"caption": "calm acoustic guitar", "lyrics": "[Instrumental]", "duration": 20})
    log("songwriter: " + written.decode(errors="replace")[:600])
    return save("music-multipart.bin", job("/synth", written))


# ---------------------------------------------------------------- the sections
def keep_server_log(area, name):
    source = ROOT / area / "logs" / "server.log"
    if source.exists():
        (OUT / f"server-{name}.log").write_bytes(source.read_bytes()[-200_000:])


def served(name, area, request, *start_words, gpu=True):
    """Start a server, use it, and always stop it. If the card has already hung (gpu), do nothing."""
    if gpu and wedged:
        skip(f"{name}: all", f"the graphics card stopped answering during '{wedged[0]}'; restart the computer first")
        return

    def start():
        reply = workbench("start", *start_words, "--json", timeout=1200)
        served.url = json.loads(reply[reply.index("{"):])["url"]

    if step(f"{name}: start", start):
        if not step(f"{name}: use", lambda: request(served.url)) and gpu:
            wedged.append(name)   # not necessarily the card, but nothing after this can be trusted
    else:
        skip(f"{name}: use", "it did not start")
        if gpu:
            wedged.append(name)
    keep_server_log(area, name)
    step(f"{name}: stop", lambda: workbench("stop") and None)


def model_section(kind, area, request):
    def install():
        workbench("install", kind, timeout=4 * HOUR)
    if step(f"{kind}: install the recommended model", install):
        served(kind, area, request, kind)


def video_section():
    if not step("video: install the recommended model", lambda: workbench("install", "video", timeout=4 * HOUR) and None):
        return

    def both(url):
        note = video(url)
        if (OUT / "image.png").exists():
            note += "; " + video(url, start_picture=True)
        return note
    served("video", "VideoGen", both, "video")


def app_section(name):
    needs = {"a1111": ["sd15"], "forge": ["sd15"], "fooocus": ["sdxl"], "comfyui": ["sd15"],
             "invokeai": ["sd15"], "koboldcpp": ["qwen3.5-4b"]}[name]

    def install():
        for model in needs:
            workbench("install", model, timeout=4 * HOUR)
        workbench("install", name, timeout=4 * HOUR)

    if not step(f"{name}: install", install):
        return
    area = "TextGen" if name == "koboldcpp" else "ImageGen"

    def use(url):
        if name in ("a1111", "forge"):
            return webui_picture(url, f"{name}.png")
        if name == "koboldcpp":
            return chat(url, "Name three colours.")
        if name == "invokeai":   # its page is a small shell that loads the rest; ask the program itself
            return "version " + json.loads(http(url + "/api/v1/app/version", timeout=300))["version"]
        return save(f"{name}-page.html", http(url + "/", timeout=300))   # the page only: no picture is made
    served(name, area, use, name, gpu=name == "koboldcpp")


def gpu_info(label):
    """What the card and its slot report: link speed and width, power, temperature, memory. A hang that
    leaves 'device lost from bus' can be the card, its power or its slot, not only software."""
    root = Path("/sys/bus/pci/devices")
    if not root.exists():
        return
    log(f"\n--- graphics card state: {label}")
    for device in sorted(root.iterdir()):
        def read(*names):
            for name in names:
                try:
                    return (device / name).read_text().strip().replace("\n", " | ")
                except OSError:
                    pass
            return "?"
        if not read("class").startswith("0x03") or read("vendor") not in ("0x1002", "0x10de"):
            continue
        log(f"{device.name}  link {read('current_link_speed')} x{read('current_link_width')}"
            f" (card can do {read('max_link_speed')} x{read('max_link_width')})")
        hw = next((device / "hwmon").glob("hwmon*"), None) if (device / "hwmon").exists() else None
        if hw:
            watts = read_number(hw / "power1_average") or read_number(hw / "power1_input")
            log(f"    power {watts / 1e6:.0f} W   temperature {read_number(hw / 'temp1_input') / 1000:.0f} C")
        log(f"    memory {read('mem_info_vram_used')} of {read('mem_info_vram_total')} bytes;"
            f" clocks {read('pp_dpm_sclk')}")


def read_number(path):
    try:
        return float(Path(path).read_text().strip())
    except (OSError, ValueError):
        return 0.0


def gpu_probe():
    """Is it the program, the card, or the computer? From the safest to the riskiest, stopping at
    the first that hangs the card (that needs a restart): another program on the card, then the image
    program on the processor, then on the card with fewer features, then as it comes."""
    gpu_info("before")
    if not step("gpuprobe: install a text model and the image model",
                lambda: (workbench("install", "text", timeout=4 * HOUR), workbench("install", "image", timeout=4 * HOUR)) and None):
        return
    heavy = "Write a 400 word story about a lighthouse keeper and a storm."
    served("gpuprobe 1: llama.cpp (text) on the card", "TextGen", lambda url: chat(url, heavy, limit=500), "text")
    if wedged:
        return log("\nEven llama.cpp hung the card, which points at the card, its power or its slot.")
    gpu_info("after the text model")
    served("gpuprobe 2: image program on the processor", "ImageGen",
           lambda url: picture(url, "gpuprobe-cpu.png", "512x512", wait=1500), "image", "--cpu", gpu=False)
    variants = [("weights in RAM, no flash attention, no direct convolution",
                 "--offload-to-cpu --attn-type off --conv-direct off"),
                ("no flash attention, no direct convolution", "--attn-type off --conv-direct off"),
                ("the program's own choice", "")]
    for number, (what, options) in enumerate(variants, 3):
        name = f"gpuprobe {number}: image program on the card, {what}"
        served(name, "ImageGen", lambda url, n=number: picture(url, f"gpuprobe-{n}.png", "512x512", wait=600),
               "image", "--extra", options)
        if wedged:
            return log(f"\nStopped at '{name}'. The lines above it passed.")
        gpu_info(f"after {what}")


def kernel_messages(since):
    """What the kernel said about the graphics card during the run, if this account may read it."""
    for command in (["journalctl", "-k", "--no-pager", "--since", since], ["dmesg", "--ctime"]):
        if shutil.which(command[0]):
            done = subprocess.run(command, capture_output=True, text=True, errors="replace")
            lines = [l for l in done.stdout.splitlines()
                     if any(w in l.lower() for w in ("amdgpu", "nvrm", "xid", "nouveau", "drm", "vulkan", "i915"))]
            if lines:
                (OUT / "kernel-gpu.log").write_text("\n".join(lines[-600:]), encoding="utf-8")
                log(f"kernel messages about graphics: {len(lines)} lines, in kernel-gpu.log")
                return
    log("could not read the kernel log (no access, or nothing about graphics)")


def info():
    for command in (["uname", "-a"], ["cat", "/etc/os-release"], ["free", "-h"], ["df", "-h", str(ROOT)],
                    ["nvidia-smi"], ["lspci"], ["git", "log", "--oneline", "-3"], ["git", "status", "--short"]):
        if shutil.which(command[0]):
            try:
                run(command, 60)
            except RuntimeError as error:
                log(str(error))
    workbench("list", timeout=900)


def unit():
    for test in sorted((ROOT / "tests").glob("test_*.py")):
        step(f"unit: {test.name}", lambda test=test: run([sys.executable, "-B", "-m", "unittest", f"tests/{test.name}"]) and None)


def cards_section():
    """A text model split across every card. The setting is put back afterwards."""
    state = json.loads(workbench("cards", "--json"))
    if state["cards_found"] < 2:
        return skip("cards", f"{state['cards_found']} graphics card(s) found; needs two")

    def use(url):
        answer = chat(url, "Explain in two sentences why the sky is blue.")
        if shutil.which("nvidia-smi"):   # to see whether every card holds part of the model
            run(["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total", "--format=csv"], 60)
        return answer

    if not step("cards: install a text model", lambda: workbench("install", "text", timeout=4 * HOUR) and None):
        return
    try:
        for setting in ("one", "all"):   # the same question both ways, to compare the times
            workbench("cards", setting)
            served(f"cards {setting}", "TextGen", use, "text")
    finally:
        workbench("cards", "all" if state["all_graphics_cards"] else "one")


def uninstall_section(really):
    step("uninstall: show the plan", lambda: workbench("uninstall") and None)
    if not really:
        return skip("uninstall: really", "--keep")
    marker = ROOT / "Creations" / "Images" / "linux-check-marker.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("uninstall must leave this alone")
    downloads = {p for p in (ROOT / "cache" / "models").rglob("*") if p.is_file()}

    def check():
        if "Would remove:\n  nothing" not in workbench("uninstall"):
            raise RuntimeError("something is still there")
        if not marker.exists():
            raise RuntimeError("it removed something from Creations")
        lost = [p for p in downloads if not p.exists()]
        if lost:
            raise RuntimeError(f"{len(lost)} downloads are gone")

    if step("uninstall: really", lambda: workbench("uninstall", "--yes", timeout=HOUR) and None):
        step("uninstall: nothing left; downloads and Creations kept", check)
        step("reinstall (should download nothing)", lambda: workbench("install", "image", timeout=4 * HOUR) and None)
    marker.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="comma-separated: " + ",".join(SECTIONS + EXTRA_SECTIONS))
    parser.add_argument("--keep", action="store_true", help="do not really uninstall")
    args = parser.parse_args()
    wanted = args.only.split(",") if args.only else SECTIONS
    unknown = set(wanted) - set(SECTIONS) - set(EXTRA_SECTIONS)
    if unknown:
        parser.error("no such section: " + ", ".join(unknown))

    OUT.mkdir(parents=True)
    began = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"
    log(f"GenerativeWorkbench check, {datetime.datetime.now()}, {platform.platform()}")
    log(f"sections: {','.join(wanted)}")
    free = shutil.disk_usage(ROOT).free / 1e9
    if not args.only and free < 100:
        log(f"Only {free:.0f} GB free; a full run may need about 100. Free some space, or choose with --only.")
        return 1
    try:
        status = json.loads(workbench("status", "--json", timeout=900))
    except Exception as error:
        log(f"the workbench itself does not run: {error}")
        return 1
    if status["running"]:
        log("A server is already running. This script will not stop it: run ./workbench.sh stop first.")
        return 1

    try:
        for section in SECTIONS + EXTRA_SECTIONS:
            if section not in wanted:
                continue
            if section == "info":
                step("info", info)
            elif section == "unit":
                unit()
            elif section == "setup":
                step("setup check", lambda: workbench("setup") and None)
                step("setup check for music", lambda: workbench("setup", "music") and None)
            elif section == "image":
                model_section("image", "ImageGen", picture)
            elif section == "vision":
                model_section("vision", "TextGen", vision)
            elif section == "text":
                model_section("text", "TextGen", lambda url: chat(url, "Explain in two sentences why the sky is blue."))
            elif section == "cards":
                cards_section()
            elif section == "video":
                video_section()
            elif section == "music":
                model_section("music", "MusicGen", music)
            elif section == "gpuprobe":
                gpu_probe()
            elif section == "agent":
                step("opencode: install (not opened)", lambda: workbench("install", "opencode", timeout=HOUR) and None)
            elif section == "uninstall":
                uninstall_section(not args.keep)
            else:
                app_section(section)
    except KeyboardInterrupt:
        log("\nInterrupted.")
    finally:
        try:
            workbench("stop")
        except Exception as error:
            log(f"could not stop: {error}")
        kernel_messages(began)
        log("\n===== SUMMARY")
        for state, name, seconds, note in results:
            log(f"{state:4}  {name:40} {seconds:7.0f} s  {note}")
        log(f"\n{sum(r[0] == 'FAIL' for r in results)} failed. Everything is in {OUT}")
    return 1 if any(r[0] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
