# RSS IR: שליטה במזגנים, מקרנים ומגברים מ-Home Assistant

רכיבי ה-ESP הם **גשר IR בלבד**. כל הקודים נמצאים ב-Home Assistant, וכל ההגדרות נעשות מהממשק.
אין צורך לצרוב קושחה ואין צורך לערוך YAML.

## דרישות
- כל רכיב ESPHome שיש לו את הפעולה `send_raw_ir_command` (`command: int[]`). כל רכיבי RSS Smart Remote הקיימים כבר כוללים אותה.
- חיבור לאינטרנט בזמן בחירת דגם, כדי להוריד את סט הקודים של הדגם. אחרי ההורדה הקובץ נשמר מקומית ב-`/config/rss_ir_codes/`.

## התקנה (פעם אחת)
**דרך HACS (מומלץ, כולל עדכונים):**

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=itamarrashi&repository=rss-ir&category=integration)

1. לוחצים על הכפתור, ואז Download.
2. מפעילים מחדש את Home Assistant.
3. מוסיפים מכשיר:

[![Add RSS IR](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=rss_ir)

**ידנית:** להעתיק את `custom_components/rss_ir` אל `/config/custom_components/rss_ir` ולהפעיל מחדש.

## הוספת מכשיר לחדר
**Settings → Devices & services → Add Integration → RSS IR**
1. סוג המכשיר (מזגן / טלוויזיה / מקרן / מגבר) ורכיב ה-IR שישדר אליו.
2. שם וחדר. ברירת המחדל לחדר היא החדר של רכיב ה-IR.
3. יצרן ודגם: מעל 360 מזגנים (Tadiran, Electra, Tornado, Gree, Elco ועוד) ו-47 מכשירי מדיה, מתוך המאגר של [SmartIR](https://github.com/smartHomeHub/SmartIR) (רישיון MIT).

המכשיר מופיע בכרטיס של החדר: מזגן ככרטיס thermostat, ומקרן/מגבר ככרטיס מדיה עם כפתור לכל פקודה.
אפשר להוסיף כמה מכשירים שרוצים לכל חדר, למשל מזגן, מקרן ומגבר בחדר העבודה.

## החלפת דגם / חדר / רכיב IR
על המכשיר: **Configure**. בוחרים דגם אחר ושומרים, והשינוי נכנס לתוקף מיד.
אם המזגן לא מגיב, נסו דגם אחר של אותו יצרן.

## מה דורש הפעלה מחדש ומה לא
| פעולה | הפעלה מחדש של HA? |
|---|---|
| הוספה, מחיקה או שינוי של מכשיר, חדר, דגם או רכיב IR | לא |
| קובץ קודים חדש ב-`/config/rss_ir_codes/local/` | לא. מופיע בפעם הבאה שפותחים את Add Integration או Configure |
| עריכה של קובץ קודים שמכשיר כבר משתמש בו | לא. ⋮ על המכשיר ← **Reload** |
| עדכון גרסה של האינטגרציה עצמה (HACS) | **כן**. זו מגבלה של HA לכל אינטגרציה |

קובץ ב-`local/` עם אותו שם כמו קובץ מובנה (למשל `optoma_hd141x.json`) מחליף את הקובץ המובנה. כך אפשר לתקן קוד בלי לחכות לגרסה חדשה.

## מכשיר שלא ברשימה
שמים קובץ JSON ב-`/config/rss_ir_codes/local/media_player/` (או ב-`.../local/climate/` למזגן), ובוחרים אותו ב-**Add Integration**. הוא יופיע תחת היצרן עם התגית `(local)`. לא צריך להפעיל מחדש ולא צריך YAML.

הכי קל לקחת את הקודים מטבלת **"IR Remote Codes"** שבמדריך של המכשיר. ברוב המקרנים והטלוויזיות זה פרוטוקול NEC: Customer code (2 בתים) ו-Data code (בית אחד). כותבים אותם ברצף, למשל `"32CD02"`:
```json
{
  "manufacturer": "Optoma",
  "supportedModels": ["HD141X"],
  "commandsEncoding": "NEC",
  "commands": {
    "on": "32CD02",
    "off": ["32CD2E", "32CD2E"],
    "volumeUp": "32CD09",
    "sources": { "HDMI 1": "32CD16" }
  }
}
```
- כשפקודה היא רשימה של כמה קודים (כמו `off` למעלה), הם נשלחים כלחיצות נפרדות בהפרש של שנייה. זה שימושי למכשירים שמבקשים אישור לכיבוי.
- שמות שמקבלים כפתור ייעודי בכרטיס המדיה: `on`, `off`, `volumeUp`, `volumeDown`, `mute`, `previousChannel`, `nextChannel` ו-`sources`. כל שם אחר (`menu`, `keystone`...) הופך לכפתור.
- פורמטים נתמכים: `NEC`, `Raw` (רשימת זמנים של ESPHome), `Base64` (Broadlink) ו-`Pronto`.

דוגמה מלאה: [codes/media_player/optoma_hd141x.json](custom_components/rss_ir/codes/media_player/optoma_hd141x.json). הקובץ הזה כבר מובנה באינטגרציה.

## עדכון המאגר (למפתח)
```
python tools/build_smartir_index.py <SmartIR repo dir> <commit sha>
```

## בדיקות (למפתח, Linux / HA dev env)
```
pip install pytest-homeassistant-custom-component
cd home_assistant && pytest
```
