# Adding a New Language

Thank you for helping translate **Korg Pa600 Set Builder**!
The app automatically discovers locale JSON files under `set_builder/locales/` — **you do not need to edit any UI code** to add a new language.

## 1. Translate the UI (Required)

1. Copy [`set_builder/locales/en.json`](set_builder/locales/en.json) to `set_builder/locales/<code>.json` (for example `es.json`, `ar.json`, `tr.json`, `ru.json`, `fr.json`).
   Use a standard 2-letter lowercase ISO 639-1 code.
2. Update the `_meta` block at the top of the file:
   ```json
   "_meta": {
     "code": "es",
     "name": "Español",
     "direction": "ltr"
   }
   ```
   Set `"direction"` to `"rtl"` for right-to-left languages (e.g. Arabic, Persian, Urdu) or `"ltr"` otherwise.
3. Translate all string values while keeping **every key** and **every `{placeholder}`** intact (for example `{count}`, `{ver}`, `{sn}`, `{ext}`).
   - Leave technical terms unchanged when appropriate (`.SET`, `.korgproj`, `STS1–4`, `PCM`, `RAM`, `MiB`, `BPM`, `PerfV1.0`, `GLOBAL/SETUP.GBL`).
   - Do **not** wrap strings in Unicode bidi isolate characters (`\u2066`/`\u2067`/`\u2069`) — the app handles bidi automatically when `"direction": "rtl"`.
   - Any missing key automatically falls back to English (`en`), then Hebrew (`he`).

Once saved, the new language appears automatically in **Settings → Language** on the next launch.
If the user's OS language matches your `<code>`, the app will auto-select it on first launch.

## 2. Translate the In-App Help Guide (Optional)

If you also want to translate the offline Help viewer:

1. Copy `set_builder/help/en/` to `set_builder/help/<code>/` (`__init__.py`, `topics_getting_started.py`, `topics_editing.py`, `topics_reference.py`).
2. Keep every topic `"id"` and internal `help://<id>` link unchanged so context-sensitive `F1` links keep working.
3. Register the new topic list in `set_builder/help/catalog.py` inside `_TOPICS_BY_LANG`.

If a language has no translated help folder yet, the Help viewer falls back to English automatically.

## 3. Add the Installer Language (Optional)

Windows installer languages are configured in [`packaging/installer.iss`](packaging/installer.iss) under `[Languages]`.
The most common Inno Setup 6 languages (`English`, `Hebrew`, `Arabic`, `Spanish`, `French`, `German`, `Italian`, `Portuguese`, `BrazilianPortuguese`, `Russian`, `Turkish`, `Greek`, `Ukrainian`, `Polish`, `Dutch`) are already enabled.

To add another built-in Inno Setup 6 language, append a line under `[Languages]`:

```iss
Name: "farsi"; MessagesFile: "compiler:Languages\Farsi.isl"
```

Verify the exact `.isl` filename exists in Inno Setup 6's `Languages\` directory so the GitHub Actions Windows build succeeds.

## 4. Validate Before Opening a PR

Run the i18n test suite (checks JSON syntax, key parity, placeholder parity, and `tr()` coverage):

```powershell
pytest tests/app/test_i18n.py -v
```

Then run the full fast suite:

```powershell
pytest -q
```

If you added a new locale, also test switching to it in **Settings → Language**, restart the app, and confirm layout direction (`LTR`/`RTL`) and dialogs look clean.
