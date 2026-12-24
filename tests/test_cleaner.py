"""Safety tests for cleaner.py. They only touch pytest's own temporary folders."""
import os, sys, time, subprocess, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import cleaner as c
FUTURE = lambda: time.time() + 3 * 86400   # makes files created now look 3 days old

def mk(p, data="x"):
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(data); return p
def names(items): return {os.path.basename(p) for p, _ in items}

def test_temp_rules(tmp_path):
    t = tmp_path / "Temp"
    for n in ("junk.tmp", "s.py", "cj.md", "claude/x", "claude-a.zip", "old/a.bin", "hasdoc/d/Report.DOCX"): mk(t / n)
    assert names(c.temp_items(t)) == set()                    # everything is recent
    assert names(c.temp_items(t, FUTURE())) == {"junk.tmp", "old"}
    fresh = mk(t / "mixed/sub/new.bin"); mk(t / "mixed/old.bin")
    os.utime(fresh, (FUTURE(), FUTURE()))
    assert "mixed" not in names(c.temp_items(t, FUTURE()))

def test_junction_never_followed(tmp_path):
    out = mk(tmp_path / "outside/keep.txt"); d = tmp_path / "Temp/old"; mk(d / "a.bin")
    for link in (d / "j", tmp_path / "Temp/top"):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(out.parent)], check=True, stdout=-3)
    assert names(c.temp_items(tmp_path / "Temp", FUTURE())) == {"old"}
    assert c.remove(str(tmp_path / "Temp/top")) == (0, True)
    assert c.remove(str(d)) == (1, False) and not d.exists()
    assert out.read_text() == "x"

def test_in_use_is_untouched(tmp_path):
    a = mk(tmp_path / "old/a.bin"); b = mk(tmp_path / "old/b.bin")
    with open(a): assert c.remove(str(tmp_path / "old")) == (0, True)
    assert a.exists() and b.exists()

def test_readonly_removed(tmp_path):
    os.chmod(mk(tmp_path / "old/a.bin"), 0o444)
    assert c.remove(str(tmp_path / "old")) == (1, False)

def test_project_caches(tmp_path):
    r = tmp_path
    for n in ("p/__pycache__/m.pyc", "q/__pycache__/m.pyc", "q/__pycache__/notes.txt", "p/.pytest_cache/CACHEDIR.TAG",
              "q/.mypy_cache/mine", "web/package.json", "web/.next/cache/c", "web/.next/BUILD_ID", "no/.next/cache/c",
              "p/node_modules/z/__pycache__/m.pyc", "p/.venv/__pycache__/m.pyc", "p/main.py", "Movies/a.mp4"): mk(r / n)
    got = {os.path.relpath(p, r).replace("\\", "/") for p, _ in c.project_caches(str(r))}
    assert got == {"p/__pycache__", "p/.pytest_cache", "web/.next/cache"}

def test_categories_only_known_places(tmp_path):
    l, a = tmp_path / "Local", tmp_path / "Roaming"
    for n in ("npm-cache/_cacache/x", "pip/Cache/x", "Google/Chrome/x"): mk(l / n)
    mk(a / "Code/CachedExtensionVSIXs/x"); mk(a / "Code/User/settings.json")
    paths = [p for _, i in c.categories(os.path.splitdrive(str(l))[0], str(l), str(a)) for p, _ in i]
    assert len(paths) == 3 and not any("Chrome" in p or "User\\settings" in p for p in paths)
