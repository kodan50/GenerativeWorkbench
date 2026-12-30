"""Windows: requirements, hardware and processes."""
import base64
import ctypes
import glob
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes

import winreg

from .common import ROOT

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4

PLATFORM = "windows"
EXE = ".exe"
INSTALLER = "winget"
DISPLAY_CLASS = "{4d36e968-e325-11ce-bfc1-08002be10318}"


# ---------------------------------------------------------------- what must be present
def missing_requirements():
    """[(what is missing, winget package or None)]. Graphics drivers are never installed for you."""
    system32 = os.path.join(os.environ["SystemRoot"], "System32")
    have = lambda dll: os.path.exists(os.path.join(system32, dll))
    missing = []
    if not all(have(d) for d in ("vcruntime140.dll", "msvcp140.dll", "vcomp140.dll")):
        missing.append(("Microsoft Visual C++ runtime", "Microsoft.VCRedist.2015+.x64"))
    if not have("vulkan-1.dll"):
        missing.append(("Vulkan (comes with your graphics driver: please install or update it yourself)", None))
    return missing


def build_tools():
    """(cmake, environment) for compiling. A tool installed a moment ago is not on the PATH yet."""
    cmake = shutil.which("cmake") or os.path.expandvars(r"%ProgramFiles%\CMake\bin\cmake.exe")
    kits = sorted(glob.glob(os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "VulkanSDK", "*", "Bin", "glslc.exe")))
    env = dict(os.environ)
    if kits:
        env["VULKAN_SDK"] = os.path.dirname(os.path.dirname(kits[-1]))
        env["PATH"] = os.path.dirname(kits[-1]) + os.pathsep + env["PATH"]
    return cmake, env


def build_backend():
    """Programs built from source use Vulkan here; a CUDA build has not been tried on Windows."""
    return "vulkan"


def cuda_host_flags():
    """Extra CMake options for a CUDA build. None are needed: Visual Studio picks its own compiler."""
    return []


def missing_build_tools(cuda=None):
    """[(what is missing, winget package)] to compile a program from source (MusicGen needs this)."""
    missing = []
    vswhere = os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe")
    compiler = os.path.exists(vswhere) and subprocess.run(
        [vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath"], capture_output=True, text=True).stdout.strip()
    if not compiler:
        missing.append(("Microsoft C++ Build Tools (compiler, several GB)", "Microsoft.VisualStudio.2022.BuildTools"))
    cmake = shutil.which("cmake") or os.path.exists(os.path.expandvars(r"%ProgramFiles%\CMake\bin\cmake.exe"))
    if not cmake:
        missing.append(("CMake", "Kitware.CMake"))
    if not glob.glob(os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "VulkanSDK", "*", "Bin", "glslc.exe")):
        missing.append(("Vulkan SDK (graphics shader compiler)", "KhronosGroup.VulkanSDK"))
    return missing


# What to ask the Build Tools installer for: the C++ compiler, with its progress shown.
_EXTRA = {"Microsoft.VisualStudio.2022.BuildTools":
          ["--override", "--passive --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"]}


def install_package(package):
    """Windows asks for administrator rights itself if the package needs them."""
    if not shutil.which("winget"):
        return False
    return subprocess.run(["winget", "install", "--exact", "--id", package, *_EXTRA.get(package, [])],
                          stdout=sys.stderr).returncode == 0


# ---------------------------------------------------------------- firewall
RULE = "GenerativeWorkbench"
PERMISSION = "Windows will ask for permission"


def manual_firewall(port):
    return None   # Windows Firewall can always be changed from here


def _powershell(script):
    return subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)


def _quoted(text):
    return "'" + str(text).replace("'", "''") + "'"


def _listener(port):
    """A PowerShell line setting $program to whatever is listening on the port."""
    return (f"$program = (Get-Process -Id (Get-NetTCPConnection -State Listen -LocalPort {int(port)} "
            "-ErrorAction Stop)[0].OwningProcess).Path\n")


def lan_allowed(port):
    """Can other computers reach a server on this port? None if it could not be checked."""
    done = _powershell(_listener(port) + f"""
$rules = @(Get-NetFirewallApplicationFilter | Where-Object Program -eq $program | Get-NetFirewallRule)
$blocked = @($rules | Where-Object {{ $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and $_.Enabled -eq 'True' }})
$allowed = @(Get-NetFirewallRule -DisplayName '{RULE} {int(port)}' -ErrorAction SilentlyContinue)
if ($blocked.Count -eq 0 -and $allowed.Count -gt 0) {{ 'yes' }} else {{ 'no' }}""")
    return {"yes": True, "no": False}.get(done.stdout.strip())


def _as_administrator(script):
    """Run a PowerShell script with administrator rights. Windows asks first."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    done = _powershell("$p = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
                       f"-ArgumentList '-NoProfile','-EncodedCommand','{encoded}'; exit $p.ExitCode")
    return done.returncode == 0


def allow_lan(port):
    """Let computers on the same private network reach the port. Removes rules that block
    the program listening there, which Windows adds when its own question is dismissed."""
    program = _powershell(_listener(port) + "$program").stdout.strip()
    if not program:
        return False
    return _as_administrator(f"""$ErrorActionPreference = 'Stop'
Get-NetFirewallApplicationFilter | Where-Object Program -eq {_quoted(program)} | Get-NetFirewallRule |
    Where-Object {{ $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' }} | Remove-NetFirewallRule
Get-NetFirewallRule -DisplayName '{RULE} {int(port)}' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName '{RULE} {int(port)}' -Direction Inbound -Protocol TCP -LocalPort {int(port)} `
    -Action Allow -Profile Private -RemoteAddress LocalSubnet | Out-Null
""")


def remove_lan_rules():
    return _as_administrator(f"Get-NetFirewallRule -DisplayName '{RULE} *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule")


def link_folder(link, target):
    """A junction: like a folder shortcut that programs follow. Needs no administrator rights."""
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


# ---------------------------------------------------------------- hardware
def _memory_status():
    class Status(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (n, ctypes.c_uint64) for n in ("total", "free", "tp", "fp", "tv", "fv", "xv")]
    status = Status(length=ctypes.sizeof(Status))
    _kernel.GlobalMemoryStatusEx(ctypes.byref(status))
    return status


def ram_mb():
    return _memory_status().total // 2**20


def boot_time():
    """When this computer last started, in seconds since 1970. (Windows' "fast startup" shutdown does not count; a restart does.)"""
    _kernel.GetTickCount64.restype = ctypes.c_ulonglong
    return int(time.time() - _kernel.GetTickCount64() / 1000)


def ram_free_mb():
    """RAM a program could still get, counting what Windows uses for file caching."""
    return _memory_status().free // 2**20


def _present_display_drivers():
    """Registry subkeys ("0000", ...) of the display adapters that are in the computer now.
    Windows keeps records for cards that have been removed, so the registry alone is not enough."""
    cm = ctypes.WinDLL("cfgmgr32")
    present_in_class = 0x100 | 0x200
    length = wintypes.ULONG()
    cm.CM_Get_Device_ID_List_SizeW(ctypes.byref(length), DISPLAY_CLASS, present_in_class)
    ids = ctypes.create_unicode_buffer(length.value)
    cm.CM_Get_Device_ID_ListW(DISPLAY_CLASS, ids, length, present_in_class)
    keys = set()
    for device_id in ctypes.wstring_at(ids, length.value).split("\0"):
        node, size = wintypes.DWORD(), wintypes.ULONG(512)
        driver = ctypes.create_unicode_buffer(256)
        if (device_id and cm.CM_Locate_DevNodeW(ctypes.byref(node), device_id, 0) == 0
                and cm.CM_Get_DevNode_Registry_PropertyW(node, 0x0A, None, driver, ctypes.byref(size), 0) == 0):
            keys.add(driver.value.rsplit("\\", 1)[-1])
    return keys


def graphics_cards():
    """[(name, memory in MB)] of the cards present. Small (built-in) graphics are left out."""
    cards = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Control\Class\{DISPLAY_CLASS}") as top:
        for subkey in sorted(_present_display_drivers()):
            try:
                with winreg.OpenKey(top, subkey) as k:
                    size = winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                    name = winreg.QueryValueEx(k, "DriverDesc")[0]
            except OSError:
                continue
            if isinstance(size, bytes):
                size = int.from_bytes(size, "little")
            if size >= 2000 * 2**20:
                cards.append((name, size // 2**20))
    return cards


# ---------------------------------------------------------------- processes
def program_env(folder):
    return None   # Windows finds the program's own libraries by itself


def lock_file(f, wait=True):
    """An exclusive lock on an open file, released when it is closed. False if taken and not waiting."""
    import msvcrt
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            if not wait:
                return False
            time.sleep(0.1)


def lower_priority():
    """Let everything else go first; programs started from here inherit it."""
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel.SetPriorityClass(_kernel.GetCurrentProcess(), 0x4000)   # below normal


def start_detached(command, log_path, cwd, env=None):
    """Start a program that keeps running after this window closes. Returns its process id."""
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    with open(log_path, "wb") as log:
        options = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=cwd,
                       env={**os.environ, **(env or {})})
        try:
            process = subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except PermissionError:   # the calling program does not allow breaking away
            process = subprocess.Popen(command, creationflags=flags, **options)
    return process.pid


def process_started_at(pid):
    """A number identifying this run of the process, or None if it is not running.
    Stored with the pid so that a reused pid is never mistaken for our server."""
    handle = _kernel.OpenProcess(0x1000, False, pid)   # query limited information
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        if not _kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:   # still active
            return None
        if not _kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        _kernel.CloseHandle(handle)


def kill(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def can_pick_folder():
    return True


def pick_folder():
    """Windows' own folder window. Returns the folder, or None if it was closed."""
    script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; "
              "$d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = 'Folder for the agent to work in'; "
              "$top = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
              "if ($d.ShowDialog($top) -eq 'OK') { $d.SelectedPath }")
    done = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True, encoding="utf-8")
    return done.stdout.strip() or None


# The "workbench" command: this folder on your own PATH. No administrator rights; only your account.
PATH_KEY = "Environment"
BIN = str(ROOT / "bin")


def _same_folder(a, b):
    return os.path.normcase(os.path.expandvars(a).rstrip("\\/")) == os.path.normcase(b.rstrip("\\/"))


def edit_path(value, folder, on):
    """A PATH value with the folder added or removed; everything else stays as it was."""
    parts = value.split(";")
    if any(p and _same_folder(p, folder) for p in parts):
        return value if on else ";".join(p for p in parts if not (p and _same_folder(p, folder)))
    return ";".join([*[p for p in parts if p], folder]) if on else value


def _read_path():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PATH_KEY) as key:
        try:
            return winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ


def on_path():
    value = _read_path()[0]
    return edit_path(value, BIN, True) == value


def set_on_path(on):
    value, kind = _read_path()
    new = edit_path(value, BIN, on)
    if new != value:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PATH_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "Path", 0, kind, new)
        # Tells Windows, so that terminals opened from now on see it.
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None)
