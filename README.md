# Z.ai Chats Exporter by Vadim R.M. ver. 2.38

Export local **ZCode © Z.ai** and **AutoClaw © Z.ai** chats to files in **Markdown, TXT, JSON and HTML** formats — including archived and deleted dialogs.

This is a desktop program for Windows 8.1 and later; it reads the local ZCode and AutoClaw chat databases and saves the selected dialogs to files — for reading, searching, printing and forwarding.
The program works only with **local copies** of the databases; you don't need to close ZCode and AutoClaw — their source databases are opened read-only when this program's local copies are updated.

This is an unofficial tool, not affiliated with Z.ai; it sends no data over the network,
performs no malicious actions, and the complete source texts of the program are open for your inspection.

**English** · [Русский](README.ru.md) · [中文](README.zh.md)

Copyright © 2026 by Vadim R. Madgazin, All Rights Reserved.

![Z.ai Chats Exporter ver. 2.38 — main program window](screenshots/ZAICHEXP-ver-2.38.png)

## Quick start

1. Download `ExportChat.exe`, `db_profiles.cfg`, `lang_russian.1`, `lang_english.2`, `lang_chinese.3` from the [release](release/) folder (or from [Releases](https://github.com/vadimrm/LLM-Chats-Exporter/releases)) into one folder.
2. Run `ExportChat.exe`. If AutoClaw or ZCode is installed on your computer, the program finds their databases by itself.
   If not — press the "Master database path" button and point to where the files are: `runtime.sqlite` (AutoClaw) or `db.sqlite` (ZCode).
3. To the question "No local copy of … data — import it?"
   answer "Yes": the program will make its own local working copy of the database; the source database is not modified.
4. Tick the chats you need by clicking their rows in the chat window, then the formats (MD, TXT, JSON, HTML), and press the "Export selected chats" button. The finished files will be in the export folder (by default — the program's own folder); open it with the "Open export folder" button.

More about the window and the files — in [MANUAL.md](MANUAL.md); what's new compared with version 2.00 — in [CHANGES.md](CHANGES.md).

## Features

- two modes — **Zcode Chats** (the `db.sqlite` database) and **AutoClaw Chats** (the `runtime.sqlite` database); the program remembers the last mode; each mode has its own chat list and its own database path;
- chat list: ☑ ticks (a click on a row, a range — with the Shift key, the "Select all" / "Clear selection" buttons), sorting by any column, the "Search chat:" field, column widths are changed with the mouse and remembered; columns "Project", "Chat", "Type", "Num.", "Tok" (context size in tokens), "Updated", "Created";
- **hidden and deleted chats**: the "Show hidden chats" checkbox reveals dialogs marked `del` (deleted), `arch` (archived), `wfchld`, `selchat` — see "Deleted chats" below;
- four formats — **MD, TXT, JSON and HTML**, each with its own set of checkboxes in the "Export options" matrix; all the selected chats and the selected formats are exported in one run; the "Write to one file" checkbox lets you get the whole export in one file (for the html format it makes a single super-contents file for the html files of the individual chats);
- **HTML** — a ready page for the browser: it opens on any device, with a "Contents" section at the top (a click takes you to the right place), human prompts highlighted with a background, printing to PDF — straight from the browser;
- **"Copy chat files"** — user attachments and files created by the model are copied to the "<chat name>.files" folder next to the export: images open from the HTML, text files — on a separate viewer page;
- a detailed header in every export: project, type, session, dates, "Messages: N / M (requests/answers)", files, models — each with its context window and output limit, context tokens with the share of the model's real window (these numbers are correct when the exporter has access to ZCode's additional files outside the SQL database — the catalog of plans and models; otherwise they are not printed), auto-compaction, total tokens spent;
- tool calls and intermediate replies — via checkboxes, with a shared limit in the "Max result length, chars" number field (0 — no limit); the "Preset: model's current context" preset — an export of what the model really sees after auto-compaction (a compacted-history summary plus the live remainder);
- cancelled ZCode turns and long prompts that the application collapsed into a pasted-text file are shown in the export with an explanation;
- "Stop export" — stops the series at any moment, even when an export has looped; the status line shows how many files are ready;
- safe database import: the local copy is refreshed via the SQLite backup API (it works while AutoClaw/ZCode are running); before the replacement it is verified, and the **three previous versions** are kept (ZCodeData / AutoClawData next to the exe);
- every text in the program can be copied: custom dialogs with selectable text, a right-click anywhere in the GUI (fields, table rows and header, status line, window title);
- interface and export language: Russian, English, Chinese — and any other one of your own: all the strings live in the editable language files `lang_russian.1`, `lang_english.2`, `lang_chinese.3` next to the exe;
- fully portable: no installation, no registry and no %APPDATA%.

## Deleted chats and recovery

The exporter shows even **deleted** chats: until the local database copy is refreshed, the dialog is still alive in it.

> **Deleted a chat by accident?** Don't close ZCode (AutoClaw). Run the exporter and search for the chat by name — most likely it is still intact in your local database copy. If it isn't there, refresh the local SQL database with the "Update SQL database" button, enable "Show hidden chats" and look for a dialog marked `del`.
> 
> **General recommendation:** refresh the local SQL database at the end of your workday. The exporter keeps the three previous database versions in the `ZCodeData` (`AutoClawData`) folders next to `ExportChat.exe`, so a chat deleted the day before can be restored from yesterday's copy (`.bak1`–`.bak3`).

## Requirements

- Windows 8.1 or newer, 64-bit (tested on 8.1, 10 and 11); the program does not run on Windows 7.
- Python, AutoClaw and ZCode are not required on this machine: local databases are ordinary files — copy them to another computer and point the program at them with the "Master database path" button.

## Install and run

The program is portable: everything it needs sits next to `ExportChat.exe` — `db_profiles.cfg` (standard database paths) and the language files `lang_russian.1`, `lang_english.2`, `lang_chinese.3` from the [release](release/) folder. Settings (`ExportChat.cfg`), local database copies (`ZCodeData`, `AutoClawData`) and the export folder appear next to it on the first launch — the program folder can be moved to another computer as a whole.

Building the program from sources (Python 3.10+): `python frontend\main.py`. Rebuilding the exe — `src\build\build.bat` (PyInstaller).

## Formats

| Format | Contents |
| --- | --- |
| `md` | Markup is preserved as is: headings, lists, tables, code |
| `txt` | Plain text: headings, lists and highlights are formatted as in the chat window, code — in blocks; output lines are at most 120 characters long — a line break is added |
| `json` | Structure: `session` (header) + `turns[]` with requests, answers, attachments, tools |
| `html` | A page for the browser with a "Contents" section: the same content as in `md`, with styling; no JS scripts |

File names: `AC-YYYY-MM-DD name.ext` / `ZC-YYYY-MM-DD name.ext`; re-exporting never overwrites an existing file (the suffix ` (1)`, ` (2)`… is added). The BOM marker in `.md`/`.txt` — via the "UTF-8 Byte Order Mark" checkbox (on by default); never in JSON and HTML.

![Z.ai Chats Exporter ver. 2.38 — an exported chat in HTML](screenshots/ZAICHEXP-ver-2.38-html.png)

## How it works

The program reads **local copies** of the databases: AutoClaw — `%APPDATA%\AutoClaw*\accounts\<id>\runtime\runtime.sqlite`, ZCode — `~/.zcode/cli/db/db.sqlite` (+ `tasks-index.sqlite`). The copy is created and refreshed via the SQLite backup API — consistent even while AutoClaw/ZCode are running; the source databases are never modified by the program. For the context line and the model limits in the export header the program also reads ZCode's catalog of plans and models (ZCode itself creates it in the `~/.zcode/` folder) together with the personal plan settings. When the "SQL database:" field is empty, the program checks only the standard places from `db_profiles.cfg` — it does not read the registry and does not search the disk. Database paths are configured in the human-editable `db_profiles.cfg` next to the exe: if the storage location changes, just edit it as text; there is no need to rebuild the exe.

## Repository layout

- `release/` — the ready package: `ExportChat.exe`, `db_profiles.cfg`, `lang_russian.1`, `lang_english.2`, `lang_chinese.3`, a quick guide;
- `src/` — sources (backend — export engines, frontend — GUI and tests, build — packaging);
- `screenshots/` — screenshots;
- `docs/dev/` — historical project documents.

## Limitations

- The database schemas are internal and undocumented: an AutoClaw/ZCode update may change them (the program will then report the error honestly and won't touch the data). The paths and formats of the databases are verified with AutoClaw 2.3.1.406 — 2.8.3 and ZCode 3.17.2.9661 — 4.2.1.
- Attachments: without the "Copy chat files" checkbox — only names, types and sizes; with it — files of up to 10 MB each are copied.
- With tool calls enabled, the file grows quickly.

## If something doesn't work

Open a bug report on GitHub:

1. go to <https://github.com/vadimrm/LLM-Chats-Exporter/issues> and press **New issue**;
2. describe the problem and the steps that lead to it;
3. attach the text of the status line or the error window — it is copied with a right-click or Ctrl+C — and mention the program version (it is in the window title).

## License

See the [LICENSE](LICENSE) file.
