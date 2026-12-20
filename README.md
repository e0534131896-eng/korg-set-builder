# Korg Pa600 Set Builder

**עברית** | [English](README.en.md)

**הורדת הגרסה האחרונה:** [GitHub Releases (Latest)](https://github.com/e0534131896-eng/korg-set-builder/releases/latest)

כלי שולחני לבדיקה, תכנון ומיזוג של תיקיות `.SET` עבור אורגן **Korg Pa600**, כולל מעקב תלויות מלא (`Style / Performance / Pad -> User Sound / DrumKit -> MultiSample / DrumSample -> SampleEntry -> PCM`), פתרון התנגשויות אוטומטי למזהי 64-bit, דה-דופליקציית אודיו ואכיפת מגבלות החומרה של האורגן.

## מגבלות החומרה הנאכפות

- **זיכרון PCM למשתמש:** `96.00 MiB` על פני עד `99` בנקי `PCM/RAM*.PCM`
- **User Sounds / DrumKits:** עד `256` סאונדים (`USER01.PCG` + `USER02.PCG`) ועד `128` סטים של תופים (`USERDK.PCG`)
- **מקצבים / Performances / פאדים:** `600` מקצבים (`FAVORITE01..12.STY` + `USER01..03.STY`), `320` ‏Performances (`BANK01..08.PRF`), `320` פאדים (`USER01..10.PAD`)

## מבנה הפרויקט

- `korg_pa/` — מפענח בינארי (`KORF`, `OC31`/`OC32`), גרף תלויות, מנוע מיזוג, עורך ומאמת
- `set_builder/` — אפליקציית שולחן עבודה מבוססת PyQt6 עם תמיכה בריבוי שפות (RTL/LTR)
- `set_builder_mvp.py` / `Launch_Set_Builder_MVP.bat` — נקודות הפעלה לאפליקציה
- `tests/` — בדיקות יחידה למנוע ולממשק (`pytest`)
- `packaging/` — סקריפטי אריזה ל-Windows (Python Embeddable + Inno Setup)
- `.github/workflows/build-windows.yml` — בנייה אוטומטית ב-CI עבור גרסה ניידת (`.exe` / `.tar.zst`) ומתקין (`Setup.exe`)

## הרצה מקומית

```powershell
pip install -r requirements-dev.txt
python set_builder_mvp.py
```

הרצת חבילת הבדיקות המהירה:

```powershell
pytest -q
```

## אריזה ל-Windows (GitHub Actions)

כל push לענף `main`/`master` או תג `v*` בונה אוטומטית את חבילות ההפצה ל-Windows באמצעות Python Embeddable + `PyQt6`:

- `KorgSetBuilder-Setup.exe` — מתקין Inno Setup (ברמת משתמש, ללא צורך בהרשאות מנהל)
- `KorgSetBuilder-Portable.exe` — קובץ הרצה נייד עם חילוץ עצמי (7-Zip ZS SFX)
- `KorgSetBuilder-Portable.tar.zst` — ארכיון נייד דחוס ב-Zstandard עם `Launch_Korg_Set_Builder.bat`

## הוספת שפות ותרגומים

האפליקציה מזהה אוטומטית קבצי תרגום (JSON) בתיקייה `set_builder/locales/` (כרגע עברית ואנגלית, כולל זיהוי אוטומטי של שפת המערכת בהפעלה הראשונה). ראו [CONTRIBUTING_LANGUAGES.md](CONTRIBUTING_LANGUAGES.md) להוראות שלב-אחר-שלב להוספת שפה חדשה לממשק, למדריך העזרה או למתקין Inno Setup.
