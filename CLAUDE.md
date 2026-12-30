# GenerativeWorkbench

Local AI generation (image, video, music, vision, text) for Windows and Linux. The program is
the Python package `workbench/`, started by `workbench.cmd` / `workbench.sh`. See `HANDOFF.md`
for state, measurements and open questions, and `README.md` for how to use it.

- Repository: kodan50/GenerativeWorkbench (public).
- Keep this file short; progress and detailed notes belong in `HANDOFF.md`.
- Models and programs are listed in `catalogs/*.toml`; platform differences stay in
  `workbench/system_linux.py` and `workbench/system_windows.py`.
- Tests: `python -m unittest` from the repository root.
- Never commit downloads, builds, models, outputs or logs (`cache/`, `engines/`, `models/`,
  `outputs/`, `logs/`, `run/`, `Creations/`, the installed pack folders; see `.gitignore`).
  No secrets in this file.
- Commands that need `sudo` ask for a password: give them to the user to run.
- Do not run stop commands unless asked, and never stop a server you did not start.
- Check each model's licence before adding it; personal use only, nothing commercial.
