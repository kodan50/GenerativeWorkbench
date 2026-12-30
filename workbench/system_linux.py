"""Linux: requirements, hardware and processes."""
import ctypes
import ipaddress
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .common import ROOT, Problem

PLATFORM = "linux"
EXE = ""
INSTALLER = "apt"


# ---------------------------------------------------------------- what must be present
def missing_requirements():
    """[(what is missing, apt package or None)]. Graphics drivers are never installed for you."""
    missing = []
    for library, package in (("libvulkan.so.1", "libvulkan1"), ("libgomp.so.1", "libgomp1")):
        try:
            ctypes.CDLL(library)
        except OSError:
            missing.append((library, package))
    nodes = list(Path("/dev/dri").glob("renderD*"))
    if not shutil.which("nvidia-smi") and nodes and not os.access(nodes[0], os.R_OK | os.W_OK):
        missing.append(("permission to use the graphics card (run: sudo usermod -aG render,video $USER, "
                        "then log out and in)", None))
    return missing


def install_package(package):
    """sudo asks for the password itself, for this one command."""
    if not shutil.which("apt-get"):
        return False
    return subprocess.run(["sudo", "apt-get", "install", package]).returncode == 0


def link_folder(link, target):
    os.symlink(target, link, target_is_directory=True)


def build_tools():
    """(cmake, environment) for compiling."""
    return "cmake", dict(os.environ)


def host_compiler_flags(nvcc_text, gxx_major, have, env=None):
    """CMake options that pick a g++ the installed nvcc supports; [] when the default is fine.

    CUDA before 12.8 does not support the newest g++ (Debian 13 ships g++ 14 with CUDA 12.4),
    and the build then fails at the final link ("undefined reference to __cxa_call_terminate").
    nvcc_text: the output of 'nvcc --version'. gxx_major: the default g++ version. have: tells
    whether a program is installed. Nothing is changed when CC, CXX or CUDAHOSTCXX is already
    set, or when nvcc is missing or newer than this list knows.
    """
    if any((os.environ if env is None else env).get(name) for name in ("CC", "CXX", "CUDAHOSTCXX")):
        return []
    found = re.search(r"release (\d+)\.(\d+)", nvcc_text or "")
    if not found or gxx_major is None:
        return []
    major, minor = int(found[1]), int(found[2])
    if major == 12:
        newest = 14 if minor >= 8 else 13 if minor >= 4 else 12
    elif major == 11:
        newest = 11
    else:
        return []
    if gxx_major <= newest:
        return []
    for n in range(newest, newest - 4, -1):
        if have(f"gcc-{n}") and have(f"g++-{n}"):
            print(f"    CUDA {major}.{minor} needs g++ {newest} or older; using g++-{n} instead of g++ {gxx_major}.",
                  file=sys.stderr)
            return [f"-DCMAKE_C_COMPILER=gcc-{n}", f"-DCMAKE_CXX_COMPILER=g++-{n}", f"-DCMAKE_CUDA_HOST_COMPILER=g++-{n}"]
    print(f"    WARNING: CUDA {major}.{minor} needs g++ {newest} or older, but only g++ {gxx_major} was found.\n"
          f"    Install it first, for example: sudo apt install g++-{newest}", file=sys.stderr)
    return []


def cuda_host_flags():
    """Extra CMake options for a CUDA build (see host_compiler_flags)."""
    if not shutil.which("nvcc"):
        return []
    nvcc = subprocess.run(["nvcc", "--version"], capture_output=True, text=True).stdout
    gxx = subprocess.run(["g++", "-dumpversion"], capture_output=True, text=True).stdout.strip().split(".")[0]   # "14\n": no dot to cut at
    return host_compiler_flags(nvcc, int(gxx) if gxx.isdigit() else None, lambda tool: bool(shutil.which(tool)))


def pick_backend(choice, has_nvidia, has_nvcc):
    """'cuda' or 'vulkan' for a program built from source. choice: 'auto', 'cuda' or 'vulkan'.
    Automatically CUDA only where there is an NVIDIA card and nvcc is already installed;
    everything else uses Vulkan, which also runs on NVIDIA cards."""
    if choice in ("cuda", "vulkan"):
        return choice
    return "cuda" if has_nvidia and has_nvcc else "vulkan"


def build_backend():
    """Which backend a program built from source uses. Set WORKBENCH_BACKEND=cuda or vulkan to force it."""
    return pick_backend(os.environ.get("WORKBENCH_BACKEND", "auto").strip().lower(),
                        bool(shutil.which("nvidia-smi")), bool(shutil.which("nvcc")))


def missing_build_tools(cuda=None):
    """[(what is missing, apt package)] to compile a program from source (MusicGen needs this)."""
    cuda = build_backend() == "cuda" if cuda is None else cuda
    needed = [("g++", "build-essential"), ("cmake", "cmake")]
    needed += [("nvcc", "nvidia-cuda-toolkit")] if cuda else [("glslc", "glslc")]
    missing = [(tool, package) for tool, package in needed if not shutil.which(tool)]
    if not cuda:
        for header, package in (("vulkan/vulkan.h", "libvulkan-dev"), ("spirv/unified1/spirv.hpp", "spirv-headers")):
            if not os.path.exists("/usr/include/" + header):
                missing.append((package, package))
    return missing


# ---------------------------------------------------------------- firewall
# ufw is the one firewall handled here. Its rules can only be read with sudo, so the rules
# added by this program are also noted in a file.
UFW_SETTINGS = Path("/etc/ufw/ufw.conf")
RULES_ADDED = Path(__file__).resolve().parent.parent / "cache" / "firewall.json"
PERMISSION = "sudo will ask for your password"


def _has_ufw():
    return bool(shutil.which("ufw")) or os.path.exists("/usr/sbin/ufw")   # sbin is not always on the PATH


def _rules_added():
    try:
        return json.loads(RULES_ADDED.read_text())
    except (OSError, ValueError):
        return []


def _save_rules(rules):
    RULES_ADDED.parent.mkdir(parents=True, exist_ok=True)
    RULES_ADDED.write_text(json.dumps(rules))


def _local_network():
    """The network this computer is on, such as 192.168.1.0/24, or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))   # sends nothing; only picks the outgoing address
            address = probe.getsockname()[0]
        done = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True)
    except OSError:
        return None
    for word in done.stdout.split():
        if word.startswith(address + "/"):
            return str(ipaddress.ip_interface(word).network)
    return None


def manual_firewall(port):
    """What to tell the user when this program cannot change the firewall itself, else None."""
    if _has_ufw() and _local_network():
        return None
    return (f"If this computer has a firewall, allow incoming TCP port {int(port)} from your local network "
            "yourself. No other port or protocol is needed.")


def lan_allowed(port):
    """True: open. False: ufw may be blocking it. None: cannot tell."""
    if manual_firewall(port):
        return None
    try:
        if "ENABLED=yes" not in UFW_SETTINGS.read_text().split():
            return True   # ufw is switched off
    except OSError:
        return None
    return any(rule["port"] == int(port) and rule["from"] == _local_network() for rule in _rules_added())


def _ufw(*words):
    command = ["sudo", "ufw", *words]
    print("Running: " + " ".join(command), file=sys.stderr)
    return subprocess.run(command, stdout=sys.stderr).returncode == 0


def allow_lan(port):
    """Let computers on the same network reach the port."""
    network = _local_network()
    if manual_firewall(port) or not _ufw("allow", "from", network, "to", "any", "port", str(int(port)),
                                         "proto", "tcp", "comment", "GenerativeWorkbench"):
        return False
    rule = {"port": int(port), "from": network}
    _save_rules([r for r in _rules_added() if r != rule] + [rule])
    return True


def remove_lan_rules():
    left = [rule for rule in _rules_added()
            if not _ufw("delete", "allow", "from", rule["from"], "to", "any", "port", str(rule["port"]), "proto", "tcp")]
    _save_rules(left)
    return not left


# ---------------------------------------------------------------- hardware
def boot_time():
    """When this computer last started, in seconds since 1970."""
    return int(time.time() - float(Path("/proc/uptime").read_text().split()[0]))


def ram_free_mb():
    """RAM a program could still get, counting what Linux uses for file caching."""
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def ram_mb():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) // 1024
    return 0


def graphics_cards():
    """[(name, memory in MB)]. NVIDIA cards come from nvidia-smi, others from the kernel."""
    if shutil.which("nvidia-smi"):
        done = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True)
        if done.returncode == 0:
            rows = (line.rsplit(",", 1) for line in done.stdout.splitlines() if "," in line)
            return [(name.strip(), int(memory)) for name, memory in rows]
    cards = []
    for path in sorted(Path("/sys/class/drm").glob("card*/device/mem_info_vram_total")):
        size = int(path.read_text())
        if size >= 2000 * 2**20:
            cards.append(("AMD", size // 2**20))   # matches the Vulkan name of AMD cards
    return cards


# ---------------------------------------------------------------- processes
def program_env(folder):
    """The downloaded programs keep their libraries next to themselves."""
    return {**os.environ, "LD_LIBRARY_PATH": str(folder)}


def lock_file(f, wait=True):
    """An exclusive lock on an open file, released when it is closed. False if taken and not waiting."""
    import fcntl
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return True
    except BlockingIOError:
        return False


def lower_priority():
    """Let everything else go first; programs started from here inherit it."""
    os.nice(10)


def start_detached(command, log_path, cwd, env=None):
    """Start a program that keeps running after this terminal closes. Returns its process id."""
    with open(log_path, "wb") as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   cwd=cwd, env={**program_env(cwd), **(env or {})}, start_new_session=True)
    return process.pid


def process_started_at(pid):
    """A number identifying this run of the process, or None if it is not running.
    Stored with the pid so that a reused pid is never mistaken for our server."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return None
    return None if fields[0] == "Z" else int(fields[19])   # Z: it has ended


def kill(pid):
    for how in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, how)
        except ProcessLookupError:
            return
        for _ in range(25):
            if process_started_at(pid) is None:
                return
            time.sleep(0.2)


def can_pick_folder():
    return False


def pick_folder():
    return None


# The "workbench" command: a two-line script where your shell already looks. Only your account.
COMMAND = Path.home() / ".local" / "bin" / "workbench"


def _command_text():
    return f'#!/bin/sh\nexec {shlex.quote(str(ROOT / "workbench.sh"))} "$@"\n'


def on_path():
    try:
        return COMMAND.read_text(encoding="utf-8") == _command_text()
    except OSError:
        return False


def set_on_path(on):
    if on:
        if COMMAND.exists() and not on_path():
            raise Problem(f"{COMMAND} is something else already; it was left as it is.")
        COMMAND.parent.mkdir(parents=True, exist_ok=True)
        COMMAND.write_text(_command_text(), encoding="utf-8")
        COMMAND.chmod(0o755)
    elif on_path():
        COMMAND.unlink()
