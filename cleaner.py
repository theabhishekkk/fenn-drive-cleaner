"""What may be cleaned, and how. No UI here, so it can be tested on dummy folders.

Rules: links are never followed; temp items must be untouched for two days;
anything a running program holds open is skipped; documents are never deleted.
"""
import ctypes
import os
import stat
import subprocess
import time

TEMP_AGE = 2 * 86400
# Loose scripts/notes in Temp are often someone's work; documents always are.
KEEP_LOOSE = {".py", ".ps1", ".js", ".ts", ".ipynb", ".md", ".txt", ".sql", ".csv", ".json"}
KEEP_DOCS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf", ".odt", ".ods", ".odp",
             ".psd", ".pst"}
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "site-packages", "windows",
             "program files", "program files (x86)", "programdata",
             "system volume information", "windowsapps"}
TAGGED = {".pytest_cache", ".mypy_cache", ".ruff_cache"}
MARK = ".fenn-cleaning"


def is_link(st):
    return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def files_in(path):
    """Yield (path, stat) of each file; raises OSError if any part is unreadable."""
    stack = [path]
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                st = e.stat(follow_symlinks=False)
                if is_link(st):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                else:
                    yield e.path, st


def size_of(path):
    try:
        return sum(st.st_size for _, st in files_in(path))
    except OSError:
        return 0


def temp_items(temp, now=None):
    """(path, size) of the top-level items of Temp that nobody has used lately."""
    cut = (now or time.time()) - TEMP_AGE
    out = []
    try:
        entries = list(os.scandir(temp))
    except OSError:
        return out
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
            if is_link(st) or e.name.lower().startswith("claude"):
                continue
            newest, size = max(st.st_mtime, st.st_ctime), st.st_size
            ext = os.path.splitext(e.name)[1].lower()
            if e.is_dir(follow_symlinks=False):
                size, keep = 0, False
                for p, s in files_in(e.path):
                    newest = max(newest, s.st_mtime, s.st_ctime)
                    size += s.st_size
                    if newest > cut or os.path.splitext(p)[1].lower() in KEEP_DOCS:
                        keep = True
                        break
                if keep:
                    continue
            elif ext in KEEP_LOOSE or ext in KEEP_DOCS:
                continue
            if newest <= cut:
                out.append((e.path, size))
        except OSError:
            continue  # can't see all of it, so leave it alone
    return out


def project_caches(root):
    """(path, size) of rebuildable build/test caches in project folders."""
    out, stack = [], [root]
    while stack:
        here = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for e in entries:
            try:
                if is_link(e.stat(follow_symlinks=False)) or not e.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            name, hit = e.name.lower(), None
            if name.startswith("$") or name in SKIP_DIRS:
                continue
            if name == "__pycache__":
                try:
                    if all(p.lower().endswith((".pyc", ".pyo")) for p, _ in files_in(e.path)):
                        hit = e.path
                except OSError:
                    pass
            elif name in TAGGED:
                if os.path.isfile(os.path.join(e.path, "CACHEDIR.TAG")):
                    hit = e.path
            elif name == ".next":
                c = os.path.join(e.path, "cache")
                if os.path.isfile(os.path.join(here, "package.json")) and os.path.isdir(c) \
                        and not is_link(os.lstat(c)):
                    hit = c
            else:
                stack.append(e.path)
            if hit:
                out.append((hit, size_of(hit)))
    return out


def categories(drive, local=None, roaming=None):
    """[(label, [(path, size), ...])] for a drive such as 'C:'."""
    local = local or os.environ.get("LOCALAPPDATA", "")
    roaming = roaming or os.environ.get("APPDATA", "")
    cats = []
    if local and os.path.splitdrive(local)[0].upper() == drive.upper():
        cats.append(("Old temp files", temp_items(os.path.join(local, "Temp"))))
        for label, p in (("npm cache", os.path.join(local, "npm-cache", "_cacache")),
                         ("pip cache", os.path.join(local, "pip", "Cache")),
                         ("VS Code installer cache",
                          os.path.join(roaming, "Code", "CachedExtensionVSIXs")),
                         ("Crash dumps", os.path.join(local, "CrashDumps"))):
            ok = roaming or not label.startswith("VS")
            if ok and os.path.isdir(p) and not is_link(os.lstat(p)):
                cats.append((label, [(p, size_of(p))]))
    else:
        cats.append(("Project build caches", project_caches(drive + "\\")))
    return cats


def _delete_tree(path):
    freed = 0
    with os.scandir(path) as it:
        entries = list(it)
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
            if is_link(st):
                # Removes the link itself, never what it points to.
                (os.rmdir if st.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY
                 else os.unlink)(e.path)
            elif e.is_dir(follow_symlinks=False):
                freed += _delete_tree(e.path)
            else:
                if st.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                    os.chmod(e.path, stat.S_IWRITE)
                os.unlink(e.path)
                freed += st.st_size
        except OSError:
            pass
    try:
        os.rmdir(path)
    except OSError:
        pass
    return freed


def remove(path):
    """Delete one item. Returns (bytes freed, skipped?).

    Windows refuses to rename a folder while a file inside it is open, so the
    rename both proves it is unused and stops an app from using it half-deleted.
    """
    try:
        st = os.lstat(path)
        if is_link(st):
            return 0, True
        if not stat.S_ISDIR(st.st_mode):
            os.unlink(path)
            return st.st_size, False
        moved = path if path.endswith(MARK) else path + MARK
        if moved != path:
            os.rename(path, moved)
        freed = _delete_tree(moved)
        return freed, os.path.exists(moved)
    except OSError:
        return 0, True


class _BinInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("size", ctypes.c_longlong),
                ("items", ctypes.c_longlong)]


def bin_size(drive):
    info = _BinInfo()
    info.cbSize = ctypes.sizeof(info)
    r = ctypes.windll.shell32.SHQueryRecycleBinW(ctypes.c_wchar_p(drive + "\\"),
                                                 ctypes.byref(info))
    return info.size if r == 0 else 0


def empty_bin(drive):
    before = bin_size(drive)
    if before:
        ctypes.windll.shell32.SHEmptyRecycleBinW(None, ctypes.c_wchar_p(drive + "\\"), 7)
    return max(0, before - bin_size(drive))


UPDATE_PS = r"""
$k='HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'
if((Test-Path $k) -or (Get-Process TiWorker,TrustedInstaller,wusa -EA SilentlyContinue)){ exit 3 }
Get-ChildItem -LiteralPath 'C:\Windows\SoftwareDistribution\Download' -Force | ForEach-Object {
  if($_.PSIsContainer){ cmd /c rd /s /q "$($_.FullName)" 2>$null }
  else { Remove-Item -LiteralPath $_.FullName -Force -EA SilentlyContinue } }
exit 0
"""


def clear_windows_update():
    """Asks for administrator rights. Returns 'ok', 'busy' or 'cancelled'."""
    import base64
    enc = base64.b64encode(UPDATE_PS.encode("utf-16-le")).decode()
    outer = ("try{$p=Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -PassThru -Wait "
             "-EA Stop -ArgumentList '-NoProfile -EncodedCommand " + enc +
             "';exit $p.ExitCode}catch{exit 9}")
    code = subprocess.run(["powershell", "-NoProfile", "-Command", outer],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=0x08000000).returncode
    return {0: "ok", 3: "busy"}.get(code, "cancelled")
