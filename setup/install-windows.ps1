<#
.SYNOPSIS
  Install Generative Workbench for the current Windows user ("Just for me") in a folder you choose, or remove it again.

.DESCRIPTION
  Models are big (tens of GB), so YOU choose the folder: everything the workbench downloads or makes lives inside it.
  The installer asks where, shows the free space on that drive, shows the plan, and asks again before it does anything:
    - copies the program (not downloads) to the folder
    - adds <folder>\bin to your user PATH, so `workbench` works in a NEW command prompt
    - adds a Start menu shortcut "Generative Workbench" (with the icon) that opens the menu
    - lists it in Settings > Apps, with an uninstaller
  No administrator rights; nothing outside your account is touched. Installing again into the same folder updates the
  program and keeps your models and pictures.

  Uninstalling removes all of the above, and ASKS before deleting what is big or yours:
    - the downloaded models, programs and caches (can be many GB), and
    - the pictures, music and videos you made, and the programs' settings.
  Whatever you keep stays in the folder, which is then left in place.

.PARAMETER Apply            Do it without asking for confirmation (scripts).
.PARAMETER Preview          Only say what would be done; change nothing.
.PARAMETER NoPrompt         Never ask a question (the folder must be given with -InstallDir, or already installed).
.PARAMETER Uninstall        Remove it again. Combine with -Apply to skip the confirmation.
.PARAMETER DeleteModels     With -Uninstall: delete downloaded models, programs and caches without asking.
.PARAMETER DeleteCreations  With -Uninstall: delete pictures/music/videos you made and settings without asking.
.PARAMETER InstallDir       Where it goes. Default: the folder it was installed to before, else asked (suggested
                            %LOCALAPPDATA%\Programs\GenerativeWorkbench).
.PARAMETER AppId            Name of the Apps entry and shortcut (default GenerativeWorkbench; only changed by tests).

.EXAMPLE
  .\install-windows.ps1                                  # asks where, shows the plan, asks again, installs
  .\install-windows.ps1 -InstallDir E:\Workbench -Apply  # no questions
  .\install-windows.ps1 -Uninstall                       # asks what to keep (also: Settings > Apps)
#>
[CmdletBinding()]
param(
    [switch]$Apply,
    [switch]$Preview,
    [switch]$NoPrompt,
    [switch]$Uninstall,
    [switch]$DeleteModels,
    [switch]$DeleteCreations,
    [string]$InstallDir = "",
    [string]$AppId = "GenerativeWorkbench"
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path      # <source>\setup
$source = Split-Path -Parent $here
$uninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppId"
$shortcut = Join-Path ([Environment]::GetFolderPath("Programs")) "Generative Workbench$(if ($AppId -ne 'GenerativeWorkbench') { " ($AppId)" }).lnk"
# The program: copied on install, deleted on uninstall. Everything else in the folder is downloads or yours.
$programItems = @("workbench", "catalogs", "locks", "bin", "extras", "ModelScanner", "setup", "smartpack",
                  "workbench.cmd", "workbench.sh", "install.ps1", "install-windows.cmd", "README.md", "API.md", "LICENSE", "INSTALL.json")
$modelAreas = @("ImageGen", "TextGen", "VideoGen", "MusicGen")      # programs and models, one folder per kind
$keptInAreas = @("outputs", "data")                                 # inside those: what you made and the programs' settings

function Say($t) { Write-Host $t }
function Fail($t) { Write-Host "workbench setup: $t" -ForegroundColor Red; exit 1 }
function Step($t) { if ($Apply) { Say "  $t" } else { Say "  would: $t" } }
function Ask($q) {
    Write-Host -NoNewline $q
    $a = [Console]::ReadLine()
    if ($null -eq $a) { return "" } else { return $a.Trim() }
}
function Same-Dir($a, $b) { return ($a.TrimEnd('\') -ieq $b.TrimEnd('\')) }
function Size-Of([string[]]$paths) {   # bytes in files and folders (missing ones count as 0)
    $n = 0
    foreach ($p in $paths) {
        if (Test-Path -LiteralPath $p) {
            $item = Get-Item -LiteralPath $p -Force
            if ($item.PSIsContainer) { $n += [int64](Get-ChildItem -LiteralPath $p -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum }
            else { $n += $item.Length }
        }
    }
    return $n
}
function Human([int64]$b) { if ($b -ge 1GB) { return ("{0:N1} GB" -f ($b / 1GB)) } elseif ($b -ge 1MB) { return ("{0:N0} MB" -f ($b / 1MB)) } else { return ("{0:N0} KB" -f ($b / 1KB)) } }
function Get-UserPath {
    $k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment")
    try { return [string]$k.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) } finally { $k.Close() }
}
function Set-UserPath([string]$value) {   # keeps %VARIABLES% unexpanded, as Windows itself does
    $k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
    try { $k.SetValue("Path", $value, [Microsoft.Win32.RegistryValueKind]::ExpandString) } finally { $k.Close() }
    try {   # tell running programs (Explorer) the environment changed; new prompts then see it
        Add-Type -Namespace WorkbenchSetup -Name Native -MemberDefinition '[DllImport("user32.dll", SetLastError=true, CharSet=CharSet.Auto)] public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);'
        $r = [UIntPtr]::Zero
        [void][WorkbenchSetup.Native]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, "Environment", 2, 5000, [ref]$r)
    } catch { }
}
function Free-Space([string]$dir) {   # free bytes on the drive that holds (or would hold) the folder; -1 if unknown
    try {
        $root = [IO.Path]::GetPathRoot([IO.Path]::GetFullPath($dir))
        if ($root -match '^[A-Za-z]:\\$') { return [int64](New-Object IO.DriveInfo($root)).AvailableFreeSpace }
    } catch { }
    return -1
}
function Installed-Dir { try { return [string](Get-ItemProperty -LiteralPath $uninstKey -ErrorAction Stop).InstallLocation } catch { return "" } }
function Running-Servers([string]$dir) {   # true if the workbench says a server is running from that folder
    $f = Join-Path $dir "cache\running.json"
    if (-not (Test-Path -LiteralPath $f)) { return $false }
    $t = (Get-Content -LiteralPath $f -Raw).Trim()
    return ($t -and $t -ne "[]" -and $t -ne "{}")
}

if (-not $Uninstall) {
    # ---------------------------------------------------------------- install
    Say "Generative Workbench for this Windows user"
    foreach ($f in @("workbench\__main__.py", "workbench.cmd", "setup\workbench.ico")) {
        if (-not (Test-Path -LiteralPath (Join-Path $source $f))) { Fail "cannot find $f in ${source}: run this from a complete copy of the repository" }
    }
    $before = Installed-Dir
    $dir = $InstallDir
    if (-not $dir -and $before -and ($NoPrompt -or $Apply)) { $dir = $before }
    if (-not $dir -and -not $NoPrompt) {
        $suggest = if ($before) { $before } else { Join-Path $env:LOCALAPPDATA "Programs\GenerativeWorkbench" }
        Say ""
        Say "  Models are large: a few GB each, tens of GB for several. Everything the workbench downloads or makes"
        Say "  stays inside the folder you choose, so pick a drive with room."
        Say ""
        Say "  Free space:"
        foreach ($d in (Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free -ne $null -and $_.Used -ne $null })) { Say ("    {0}:  {1} free" -f $d.Name, (Human $d.Free)) }
        Say ""
        $a = Ask "  Install folder [Enter = $suggest]: "
        $dir = if ($a) { $a.Trim('"') } else { $suggest }
    }
    if (-not $dir) { Fail "no install folder: give -InstallDir, or run without -NoPrompt to be asked" }
    if (-not [IO.Path]::IsPathRooted($dir)) { Fail "the folder must be a full path such as E:\Workbench (not $dir)" }
    $dir = [IO.Path]::GetFullPath($dir).TrimEnd('\')
    if (Same-Dir $dir $source) { Fail "that is the folder this installer is running from. Pick a different one; it copies the program there." }
    if ($dir.StartsWith($source + "\", [StringComparison]::OrdinalIgnoreCase)) { Fail "pick a folder outside ${source}" }
    if ($dir -match '[;&^%]' ) { Fail "the folder name has a character that breaks PATH or command lines (; & ^ %). Pick another." }
    if ($dir -match '^[A-Za-z]:$' -or $dir.Length -le 3) { Fail "pick a folder, not a whole drive (for example $($dir.TrimEnd('\'))\Workbench)" }
    $ours = $programItems + $modelAreas + @("engines", "models", "stable-diffusion.cpp", "acestep.cpp", "Addons", "cache", "Creations", "outputs", "logs", "run", "settings.json")
    if (Test-Path -LiteralPath $dir) {   # empty, a previous install, or what an uninstall kept: fine. Anything else is somebody's folder.
        $others = @(Get-ChildItem -LiteralPath $dir -Force | Where-Object { $ours -notcontains $_.Name })
        if ($others.Count -gt 0) { Fail "$dir already has other files in it ($($others[0].Name)). Pick an empty or new folder, or the one it was installed in before." }
    }
    $free = Free-Space $dir
    $upgrade = Test-Path -LiteralPath (Join-Path $dir "workbench\__main__.py")
    Say ""
    Say "  folder:  $dir$(if ($upgrade) { '   (already installed there: the program is updated, models and pictures are kept)' })"
    if ($free -ge 0) { Say "  free on that drive: $(Human $free)$(if ($free -lt 20GB) { '   <- little room for models' })" }
    Say ""
    Step "copy the program (about $(Human (Size-Of ($programItems | ForEach-Object { Join-Path $source $_ })))) to $dir"
    $path = Get-UserPath
    $bin = Join-Path $dir "bin"
    $has = @($path -split ";" | Where-Object { $_ -and (Same-Dir $_ $bin) }).Count -gt 0
    if ($has) { Say "  your user PATH already has $bin" } else { Step "add $bin to your user PATH (new command prompts see it; open ones do not)" }
    Step "add the Start menu shortcut 'Generative Workbench' (opens the menu)"
    Step "register it in Settings > Apps (the uninstaller asks whether to keep your models)"
    if ($before -and -not (Same-Dir $before $dir)) { Say "  NOTE: it was installed in $before before. That copy is not moved; uninstall it first if you do not want both." }
    if (-not $Apply) {
        if ($Preview -or $NoPrompt) { Say "That was a preview. Add -Apply to do it."; return }
        $go = Ask "Type yes to do this now, anything else to stop: "
        if ($go -ne "yes") { Say "Nothing was changed."; return }
        $Apply = [switch]$true
    }
    Say ""
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    foreach ($item in $programItems) {
        $src = Join-Path $source $item
        if (-not (Test-Path -LiteralPath $src)) { continue }
        $dst = Join-Path $dir $item
        if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }   # the program only: never downloads
        Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
    }
    Get-ChildItem -LiteralPath $dir -Recurse -Force -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
    Say "  copied the program"
    # where this copy came from, for `workbench update` (not written when the source is not a git checkout: an earlier INSTALL.json stays)
    $git = Get-Command git -ErrorAction SilentlyContinue
    if ($git -and (Test-Path -LiteralPath (Join-Path $source ".git"))) {
        try {
            $repo = ([string](& git -C $source remote get-url origin)).Trim() -replace '(?<=//)[^/@\s]+@', ''     # never store a token
            $branch = ([string](& git -C $source branch --show-current)).Trim()
            $commit = ([string](& git -C $source rev-parse HEAD)).Trim()
            if ($repo -and $branch -and $commit) {
                [ordered]@{ repo = $repo; branch = $branch; commit = $commit; installed = (Get-Date -Format s) } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dir "INSTALL.json") -Encoding UTF8
                Say "  recorded where it came from ($branch at $($commit.Substring(0, 8))), for: workbench update"
            }
        } catch { Say "  (could not record where it came from; workbench update will need --repo and --branch)" }
    }
    if (-not $has) { Set-UserPath ($(if ($path) { $path.TrimEnd(';') + ";" } else { "" }) + $bin); Say "  added $bin to your user PATH" }
    $sh = New-Object -ComObject WScript.Shell
    $lnk = $sh.CreateShortcut($shortcut)
    $lnk.TargetPath = Join-Path $dir "workbench.cmd"
    $lnk.WorkingDirectory = $dir
    $lnk.IconLocation = (Join-Path $dir "setup\workbench.ico") + ",0"
    $lnk.Description = "Local AI generation: images, video, music, vision, text"
    $lnk.Save()
    Say "  added the Start menu shortcut"
    $script = Join-Path $dir "setup\install-windows.ps1"
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$script`" -Uninstall -AppId $AppId -InstallDir `"$dir`""
    New-Item -Path $uninstKey -Force | Out-Null
    $p = @{
        DisplayName = "Generative Workbench"; DisplayVersion = (Get-Date -Format "yyyy.MM.dd"); Publisher = "Generative Workbench"
        InstallLocation = $dir; InstallDate = (Get-Date -Format "yyyyMMdd"); DisplayIcon = (Join-Path $dir "setup\workbench.ico")
        UninstallString = $cmd
    }
    foreach ($n in $p.Keys) { New-ItemProperty -Path $uninstKey -Name $n -Value $p[$n] -PropertyType String -Force | Out-Null }
    New-ItemProperty -Path $uninstKey -Name NoModify -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $uninstKey -Name NoRepair -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $uninstKey -Name EstimatedSize -Value ([int]((Size-Of @($dir)) / 1KB)) -PropertyType DWord -Force | Out-Null
    Say "  listed in Settings > Apps"
    Say ""
    Say "Done. Open the Start menu and type 'Generative Workbench', or open a NEW command prompt and type:  workbench"
    Say "The first start downloads Python and the tools it needs into $dir (about 100 MB)."
    return
}

# -------------------------------------------------------------------- uninstall
$dir = $InstallDir
if (-not $dir) { $dir = Installed-Dir }
if (-not $dir) { Fail "it does not look installed (no Settings > Apps entry). Give -InstallDir to remove a folder." }
$dir = [IO.Path]::GetFullPath($dir).TrimEnd('\')
if ($dir.Length -le 3 -or -not (Test-Path -LiteralPath (Join-Path $dir "workbench.cmd"))) { Fail "$dir does not look like a Generative Workbench folder (no workbench.cmd): nothing was removed" }
if (Test-Path -LiteralPath (Join-Path $dir ".git")) { Fail "$dir is a git clone (the repository), not an installed copy: nothing was removed" }
if (Running-Servers $dir) { Fail "something is still running. Stop it first with:  workbench stop   (then uninstall again)" }
$interactive = -not $NoPrompt -and -not $Apply

# Size and ask first, while the files are still there; then run from a temporary copy, as this script is in the folder.
$modelPaths = @(); foreach ($a in $modelAreas) {
    $ap = Join-Path $dir $a
    if (Test-Path -LiteralPath $ap) { $modelPaths += @(Get-ChildItem -LiteralPath $ap -Force | Where-Object { $keptInAreas -notcontains $_.Name } | ForEach-Object { $_.FullName }) }
}
$modelPaths += @("engines", "models", "stable-diffusion.cpp", "acestep.cpp", "Addons", "cache", "settings.json" | ForEach-Object { Join-Path $dir $_ })
$modelPaths = @($modelPaths | Where-Object { Test-Path -LiteralPath $_ })
$madePaths = @("Creations", "outputs" | ForEach-Object { Join-Path $dir $_ })
foreach ($a in $modelAreas) { foreach ($k in $keptInAreas) { $madePaths += Join-Path $dir "$a\$k" } }
$madePaths = @($madePaths | Where-Object { Test-Path -LiteralPath $_ })
$modelBytes = Size-Of $modelPaths; $madeBytes = Size-Of $madePaths

Say "Removing Generative Workbench for this Windows user"
Say "  folder:  $dir"
Say "  removed always: the program, the PATH entry, the Start menu shortcut, the Settings > Apps entry"
$delModels = [bool]$DeleteModels; $delMade = [bool]$DeleteCreations
if ($interactive) {
    Say ""
    if ($modelPaths.Count) {
        Say "  Downloaded models, programs and caches: $(Human $modelBytes)"
        $delModels = (Ask "  Delete them too? You would have to download them again. [yes/no, Enter = no]: ") -eq "yes"
    }
    if ($madePaths.Count) {
        Say "  What you made (pictures, music, videos) and the programs' settings: $(Human $madeBytes)"
        $delMade = (Ask "  Delete those too? [yes/no, Enter = no]: ") -eq "yes"
    }
    Say ""
    Say "Plan: remove the program; $(if ($delModels) { 'DELETE' } else { 'keep' }) models and caches; $(if ($delMade) { 'DELETE' } else { 'keep' }) what you made."
    if ((Ask "Type yes to do this now, anything else to stop: ") -ne "yes") { Say "Nothing was changed."; return }
    $Apply = [switch]$true
} elseif (-not $Apply) {
    Say "  models and caches ($(Human $modelBytes)): $(if ($delModels) { 'would be deleted' } else { 'kept (add -DeleteModels to delete)' })"
    Say "  what you made ($(Human $madeBytes)): $(if ($delMade) { 'would be deleted' } else { 'kept (add -DeleteCreations to delete)' })"
}
if ($Apply -and $here.StartsWith($dir + "\", [StringComparison]::OrdinalIgnoreCase)) {   # we live in the folder being deleted: carry on from a temporary copy
    $tmp = Join-Path $env:TEMP "workbench-uninstall.ps1"
    Copy-Item -LiteralPath $MyInvocation.MyCommand.Path -Destination $tmp -Force
    $a = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $tmp, "-Uninstall", "-Apply", "-NoPrompt", "-AppId", $AppId, "-InstallDir", $dir)
    if ($delModels) { $a += "-DeleteModels" }
    if ($delMade) { $a += "-DeleteCreations" }
    & powershell.exe @a
    exit $LASTEXITCODE
}
$bin = Join-Path $dir "bin"
$path = Get-UserPath
$keep = @($path -split ";" | Where-Object { $_ -and -not (Same-Dir $_ $bin) })
if ($keep.Count -ne @($path -split ";" | Where-Object { $_ }).Count) {
    Step "take $bin out of your user PATH"
    if ($Apply) { Set-UserPath ($keep -join ";") }
} else { Say "  $bin is not in your user PATH" }
if (Test-Path -LiteralPath $shortcut) { Step "remove the Start menu shortcut"; if ($Apply) { Remove-Item -LiteralPath $shortcut -Force } }
if (Test-Path -LiteralPath $uninstKey) { Step "remove the Settings > Apps entry"; if ($Apply) { Remove-Item -LiteralPath $uninstKey -Recurse -Force } }
foreach ($item in $programItems) {
    $p = Join-Path $dir $item
    if (Test-Path -LiteralPath $p) { Step "delete $item"; if ($Apply) { Remove-Item -LiteralPath $p -Recurse -Force } }
}
foreach ($leftover in @("logs", "run")) { $p = Join-Path $dir $leftover; if (Test-Path -LiteralPath $p) { Step "delete $leftover"; if ($Apply) { Remove-Item -LiteralPath $p -Recurse -Force } } }
if ($delModels) { foreach ($p in $modelPaths) { if (Test-Path -LiteralPath $p) { Step "delete $p"; if ($Apply) { Remove-Item -LiteralPath $p -Recurse -Force } } } }
if ($delMade) { foreach ($p in $madePaths) { if (Test-Path -LiteralPath $p) { Step "delete $p"; if ($Apply) { Remove-Item -LiteralPath $p -Recurse -Force } } } }
if ($Apply) {
    foreach ($a in $modelAreas) { $ap = Join-Path $dir $a; if ((Test-Path -LiteralPath $ap) -and -not (Get-ChildItem -LiteralPath $ap -Force)) { Remove-Item -LiteralPath $ap -Force } }
    if (-not (Get-ChildItem -LiteralPath $dir -Force)) { Remove-Item -LiteralPath $dir -Force; Say "  removed the empty folder $dir" }
    else { Say "  kept in ${dir}: $(((Get-ChildItem -LiteralPath $dir -Force | ForEach-Object { $_.Name }) -join ', '))" }
    Say "Generative Workbench is removed from this Windows user."
    if ($MyInvocation.MyCommand.Path -ieq (Join-Path $env:TEMP "workbench-uninstall.ps1")) { Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue }
} else { Say "That was a preview. Add -Apply to do it." }
