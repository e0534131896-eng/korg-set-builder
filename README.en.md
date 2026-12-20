# Korg Pa600 Set Builder

[עברית (ברירת מחדל)](README.md) | **English**

**Download Latest Release:** [GitHub Releases (Latest)](https://github.com/e0534131896-eng/korg-set-builder/releases/latest)

Desktop toolkit for inspecting, planning, and merging `.SET` folders for the **Korg Pa600** arranger keyboard with full dependency tracking (`Style / Performance / Pad -> User Sound / DrumKit -> MultiSample / DrumSample -> SampleEntry -> PCM`), automatic 64-bit ID collision resolution, audio deduplication, and hardware limit enforcement.

## Hardware Limits Enforced

- **User PCM RAM:** `96.00 MiB` across at most `99` `PCM/RAM*.PCM` banks
- **User Sounds / DrumKits:** `256` User Sounds (`USER01.PCG` + `USER02.PCG`) and `128` User DrumKits (`USERDK.PCG`)
- **Styles / Performances / Pads:** `600` Styles (`FAVORITE01..12.STY` + `USER01..03.STY`), `320` Performances (`BANK01..08.PRF`), `320` Pads (`USER01..10.PAD`)

## Project Structure

- `korg_pa/` — Binary parser (`KORF`, `OC31`/`OC32`), dependency graph, merger, editor, and validator
- `set_builder/` — PyQt6 multilingual (RTL/LTR) Set Builder desktop application
- `set_builder_mvp.py` / `Launch_Set_Builder_MVP.bat` — Application entrypoints
- `tests/` — Engine and UI unit tests (`pytest`)
- `packaging/` — Windows embeddable Python + Inno Setup build scripts
- `.github/workflows/build-windows.yml` — Automated CI build for Portable (`.exe` / `.tar.zst`) and Installer (`Setup.exe`)

## Running Locally

```powershell
pip install -r requirements-dev.txt
python set_builder_mvp.py
```

Run the fast test suite:

```powershell
pytest -q
```

## Windows Packaging (GitHub Actions)

Every push to `main`/`master` or tag `v*` builds Windows distributions using Python Embeddable + `PyQt6`:

- `KorgSetBuilder-Setup.exe` — Inno Setup installer (per-user, no admin required)
- `KorgSetBuilder-Portable.exe` — Zstandard self-extracting portable executable (7-Zip ZS SFX)
- `KorgSetBuilder-Portable.tar.zst` — Zstandard-compressed portable archive with `Launch_Korg_Set_Builder.bat`

## Adding Languages / Translations

The app auto-discovers JSON locales in `set_builder/locales/` (currently Hebrew and English, with OS language auto-detection on first launch). See [CONTRIBUTING_LANGUAGES.md](CONTRIBUTING_LANGUAGES.md) for step-by-step instructions on adding a new UI language, Help guide, or Inno Setup installer language.
