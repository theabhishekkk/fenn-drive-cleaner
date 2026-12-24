# Drive Cleaner for Fenn

Clean C: or D: in one click from the notch. Drive Cleaner only removes files that apps rebuild by themselves, such as old temp files and package caches.

**Needs:** Windows 10 or 11 and Python 3.8+ on `PATH`. No packages to install.

## How to use it

- Press **C:** or **D:** on the tile. Cleaning starts at once, with no confirmation.
- Click the tile outside the buttons to open the page, which shows free space and what can be cleaned.

## What it deletes

| Where | What |
|---|---|
| The drive with your user profile (usually C:) | Items in your Temp folder untouched for 2 days, npm cache, pip cache, VS Code's cached extension installers, crash dumps |
| The other drive | Build and test caches inside projects: `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.next/cache` |
| Optional, on the page | That drive's Recycle Bin (off by default) |
| Optional, on the page | Windows Update downloads (asks for administrator permission) |

Deletion is permanent. Nothing goes to the Recycle Bin.

## What it leaves alone

- Downloads, documents, browser data and installed apps.
- In Temp: folders containing Office documents or PDFs, loose scripts and notes, and anything whose name starts with `claude`.
- Any folder with a file open in a running program.
- Links and junctions: they are never followed.
- `node_modules` and Python virtual environments.

## Tests

The safety rules are tested on dummy folders (Windows only):

```powershell
pip install pytest
python -m pytest
```

## Privacy

It makes no network requests and collects nothing. Its one setting is saved in `FENN_DATA_DIR`.

## License

MIT
