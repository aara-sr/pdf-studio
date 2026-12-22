# PageDesk

Offline Windows desktop app to merge, split, reorder, rotate and delete PDF pages.
Python 3.11, PySide6 (interface), pikepdf (reading/writing), pypdfium2 (previews).

- Run: `run.bat` (or `.venv\Scripts\python.exe main.py [files]`)
- Test: `.venv\Scripts\python.exe -m pytest -q tests` (no window appears)
- Build: `build.bat` makes `dist\PageDesk\PageDesk.exe`. Then check it with
  `PageDesk.exe --self-test in.pdf out.pdf` (exit code 0 = opens, draws, saves).

## Layout
- `pagedesk/engine.py`: all PDF logic, no Qt. Document = list of PageRef; undo = old lists; `write_pdf` makes output.
- `pagedesk/renderer.py`: the only place pdfium may be called (one thread; it is not thread-safe).
- `pagedesk/page_view.py`: thumbnail grid and drag and drop.
- `pagedesk/dialogs.py`: split, large preview, `run_busy` for slow work.
- `pagedesk/main_window.py`: actions and toolbar. Document changes go through `_edit`.

## Rules
- Source files are read into memory (decrypted once on load) and never modified in place.
- Saves go to a temporary file, then replace the target. Split never overwrites files.
- Deleted pages' content must not remain in saved files (there is a test).
