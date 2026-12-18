# Project Memory — Korg Pa600 Set Editor

## Purpose
Local toolkit for inspecting, editing, planning, and merging `.SET` folders for the **Korg Pa600** arranger keyboard with full dependency tracking (`Style/Perf/Pad → User Sound/DrumKit → MultiSample/DrumSample → SampleEntry → PCM`), ID/slot remapping, audio deduplication, and hardware limit enforcement.

## Pa600 Hardware Limits
- **User PCM RAM:** `96.00 MiB` (`PA600_MAX_PCM_BYTES = 96 * 1024 * 1024`) across at most `99` `PCM/RAM*.PCM` banks.
- **User Sounds / DrumKits:** `256` User Sounds (`USER01.PCG` + `USER02.PCG`) and `128` User DrumKits (`USERDK.PCG`).
- **Styles / Performances / Pads:** `600` Styles (`FAVORITE01..12.STY` + `USER01..03.STY`, 40/bank), `320` Performances (`BANK01..08.PRF`, 40/bank), `320` Pads (`USER01..10.PAD`, 32/bank).

## Architecture
- **`korg_pa/`** — Core binary parser, dependency graph, merger, editor, and validator:
  - Containers & codecs: `korf.py` (`KORF` BE TLV), `oc31.py` (`OC31`/`OC32` LZ77 + XOR checksum).
  - Format parsers/patchers: `kmp.py` (`RAM.KMP`), `pcm.py` (`PCM/RAM*.PCM` 66B header + `S16BE`), `pcg.py` (`USER*.PCG`), `bank_names.py` (`GLOBAL/SETUP.GBL` `GlobalEdit` 12 Favorite Style bank names), `performance.py` (`PERFORM/*.PRF`, `STYLE/*.STY` `0x02` `02000308` & `0x07` `PerfV0.2`/`V0.3`/`V1.0` + `exclude_sections` STS reset, `PAD/*.PAD` `0x09` Track 0 volume).
  - Engine: `dependency_graph.py` (`SetDependencyGraph` with `include_sections` STS filtering), `merger.py` (`_merge_core` with content-verified 64-bit ID collision allocation, `style_sts_masks`, `Perf`/`Pad` import), `editor.py` (`commit_edit_session`, `ImportStylesOp`, `ImportPerformancesOp`, `ImportSoundsOp`, `ImportPadsOp`, `CleanUnusedPcmOp`), `validator.py` (`validate_set_session`, `verify_built_set`), `set_loader.py`.
- **`set_builder/` + `set_builder_mvp.py` + `Launch_Set_Builder_MVP.bat`** — Lightweight PyQt6 RTL Set Builder MVP (`theme.py`, `models.py`, `worker.py`, `project_io.py`, `properties_panel.py`, `organ_preview.py`, `main_window.py`): Dark charcoal-slate studio shell (`STUDIO_QSS` in `theme.py`) with single-row header (`אפשרויות ▾` menu for auto-relocate, `96.00 MiB` RAM meter, primary build button), Tab 0 `הסט הסופי` (`OrganPreviewWidget(mode="target")`) + per-`.SET` tabs (`mode="source"`), authentic Pa600 LCD enhanced with slot numbers (`01..08`), `STS1–4` indicator dots, and bank/page edge status bars, plus dark `PropertiesPanel` with `STS1–4` toggle pills.
- **Packaging & CI:** `packaging/build_embed.ps1` (Python 3.13.3 embeddable + `PyQt6` → `KorgSetBuilder-Portable.zip`), `packaging/installer.iss` (Inno Setup → `KorgSetBuilder-Setup.exe`), `.github/workflows/build-windows.yml`.
- **Archived locally (`_archive/`, gitignored):** Legacy `korg_pa_gui/`, Excel CLI workflow (`set_to_excel.py`, `excel_to_set.py`, `excel_planner.py`, `*.xlsx`), `knowledge/`, and design/spec docs.

## Key Conventions & Verified Lessons
- **Uniform feature coverage across Styles, Performances, and Pads:** Whenever a UI or editing feature is added to `set_builder/` (tree hierarchy, rename, Organ Preview, filtering, RAM delta), apply it uniformly to **Styles, Performances, and Pads** (never Styles-only unless hardware-specific like `GlobalEdit` 12 Favorite Style bank names).
- **Cross-SET 64-bit ID collisions:** Unrelated `.SET`s can share identical 64-bit `sample_id`/`drum_sample_id`/`multisample_id` values; `merger.py` verifies content/audio fingerprints before deduplicating and allocates fresh unique IDs on collisions.
- **Batch launchers (`.bat`):** Keep `.bat` files pure ASCII using `%LOCALAPPDATA%\Python\bin\python.exe` (with `python` fallback); non-ASCII paths in `.bat` files break `cmd.exe` under `chcp 65001`.
- **Windows attributes & PowerShell:** Korg `.SET` files may carry `+H/+S/+R` attributes (`_write_bytes` unlinks before writing). PowerShell 5.1 here uses `;` instead of `&&`.
- **Python & Tests:** Python 3.15 (`C:\Users\אלי\AppData\Local\Python\bin\python.exe`, `pytest`, `PyQt6`, `openpyxl`). Tests are organized into `tests/engine/`, `tests/app/`, and `tests/legacy/` with `slow` and `legacy` markers excluded by default in `pyproject.toml` (`pytest -q` runs the fast suite in ~7s; `pytest -q -o addopts=` runs all tests; `pytest -q -m slow` runs heavy integration tests).

## Current Status & Next Steps
- **Completed:** Implemented the full Set Builder MVP features plus follow-up UX & stability improvements: Style Tempo editing with original default display/reset and multi-select/page/bank batch apply (`30..250 BPM`), Pad proportional volume scaling (`0%–200%`), L->R clickable `STS1–4` bar below LCD (single source of truth), distinct custom-STS indicator dot on slots (`#F43F5E` when 0 STSs, `#A855F7` when partial), RTL search bar in `QTabWidget` left corner (`Ctrl+F` + scope selector), unified dark-themed RTL Hebrew `SetBrowserDialog` (`set_browser_dialog.py`) for multi-set import and `.SET` export with inline build progress bar, crash-recovery autosave (`~/.korg_set_builder/autosave_recovery.korgproj`, cleared only on explicit save or clean discard), Style raw accompaniment weight + per-STS per-sound MB breakdown, fixed Target empty-slot `UnboundLocalError` crash, bank/slot collision guard disabling Copy on occupied destinations, and multi-select copy with `fill_free` / `keep_pos` placement modes. Full fast `pytest -q` suite: `317 passed, 16 deselected in 43.14s`.
- **Next:** Manual UI verification of `Launch_Set_Builder_MVP.bat` by the user and hardware verification of generated `.SET`s on Korg Pa600 (always USB-backup first).
