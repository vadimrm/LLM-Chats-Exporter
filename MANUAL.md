# Z.ai Chats Exporter — user manual (ver. 2.38)

**English** · [Русский](MANUAL.ru.md) · [中文](MANUAL.zh.md)

A supplement to [README.md](README.md): every element of the window, the program's files and how they work. This document does not change the program — if in doubt, trust the program.

![Z.ai Chats Exporter ver. 2.38 — main program window](screenshots/ZAICHEXP-ver-2.38.png)

## 1. General

- One exe (`ExportChat.exe`), fully portable: settings, language files and local database copies live next to the exe; the registry and %APPDATA% are not used.
- The source AutoClaw/ZCode databases are never modified: the program works with its own copies (copied via the SQLite backup API, opened in the read-only mode).
- A second launch does not open a second window: the existing one is brought to the front.
- Minimum system: Windows 8.1 (64-bit); the program does not run on Windows 7.
- Window title: "Z.ai Chats Exporter by Vadim R.M. ver. 2.38 - AutoClaw and ZCode chat export" (in the Russian interface — "… - экспорт диалогов AutoClaw и ZCode"). The icon is a "quill feather". A right-click on an empty spot of the window copies the whole title.

## 2. Install and run

- The program folder contains `ExportChat.exe`, `db_profiles.cfg` (standard database paths), the language files `lang_russian.1`, `lang_english.2`, `lang_chinese.3` and a short guide, `README.txt`. No installation is needed: put the files in any folder (a flash drive will do) and run `ExportChat.exe` with a double-click.
- On the first launch, `ExportChat.cfg` (the settings; if it is missing, they are created from scratch) and the `ZCodeData` / `AutoClawData` folders — the working database copies — appear next to the exe. The program folder can be moved to another computer as a whole, settings included.
- A computer without Python, AutoClaw and ZCode will do: only the database files are needed — bring them on a flash drive and point the program at them with the "Master database path" button.
- A corrupt `ExportChat.cfg` is saved as `.err`, and the settings are created anew (the message "ExportChat.cfg is corrupt — saved as .err, settings recreated").

## 3. AutoClaw and ZCode modes

- The **Zcode Chats** / **AutoClaw Chats** radio buttons (Zcode on the left) choose the source of the chats. Each mode has its own chat list, its own ticks and its own database path; the program remembers the last mode.
- Which database belongs to which mode: AutoClaw — `runtime.sqlite`, ZCode — `db.sqlite` (and the second database, `tasks-index.sqlite` — project names are taken from it).
- Chats in the list are grouped by project: the project name is on the top row of a block, with "•" below it; inside a project the chats are sorted by the selected rule, and the projects — by the parameters of their "top" chat. Chats without a project (for example, ZCode Tasks) stand separately.
- Some rows of the "Export options" matrix belong to one mode only and are not shown in the other: "Show service files" — AutoClaw only, "Current context only" — ZCode only.

## 4. Chat database: path, local copy, "Update SQL database"

- **Auto-search.** While the "SQL database:" field is empty, the program checks only the standard places from the `db_profiles.cfg` file (section 13); it does not read the registry and does not search the disk.
- **"Master database path".** Choose the database file manually — `runtime.sqlite` for AutoClaw or `db.sqlite` for ZCode; the list loads right after the choice. Paths are remembered separately for each mode. For ZCode, the main file is required: for any other file the program answers "Not the main database file — … is required".
- **Local copy.** From the database you point at, the program makes a working copy in the `AutoClawData` or `ZCodeData` folder next to the exe and asks for permission: "No local copy of … data — import it?" — answer "Yes". From then on the working copy is read; the source database is not modified. The copying goes through the SQLite backup API — there is no need to close AutoClaw/ZCode. The case "source database = working copy" is rejected with the status "Cannot copy the database into itself".
- **"Update SQL database".** Takes a fresh copy from the source database and reloads the list — this is how new chats and the changes made while the program was open get into the list. It is a safe import: the source database is copied to a temporary file and verified, the previous copy is moved to the backups (`.bak1`–`.bak3` — three previous versions), the new one takes its place; if anything fails, everything is rolled back. If the source database is not found — the red status "Master database … not found — set the „Master database path“; chats still work from the local copy".
- For ZCode, the second database, `tasks-index.sqlite` (project names), is copied too. If it is not found — the import is "minimal" and the status is yellow: "Copy imported; companion files not found — old ones moved to backups, functionality will be limited".
- If the program is busy (an export or a load is running), the click is not lost: the status says "The program is busy — wait until it finishes; the list will refresh by itself", and the request is carried out afterwards.
- After the list has loaded, the status line shows: "Conversations: N · copy of …".

## 5. Chat list

- **Columns:** ☑, "Project", "Chat", "Type", "Num." (requests/answers), "Tok" (the context size of the last request, abbreviated: "912K"; "912К" in the Russian interface), "Updated", "Created".
- **Ticks ☑.** A click on a row ticks the chat (ticked rows are light blue), a second click removes the tick. A click with Shift held ticks all the chats from the previous click to this one, leaving the rest alone; the chats already ticked are not unticked. "Select all" / "Clear selection" apply to all the visible rows.
- **Sorting.** A click on a column header — ascending ↑ / descending ↓.
- **"Search chat:".** Filters the table by name. Chats hidden by the filter are not exported: "Select all" ticks only what is visible.
- **"Show hidden chats".** Shows the dialogs hidden by default; the "Type" column explains the reason: `del` — deleted, `arch` — archived, `wfchld` — a workflow agent's child session, `selchat` — a context copy (side-chat); empty ("—") — an ordinary visible chat. A chat where a task ran without the owner is an ordinary one, not hidden.
- **Column widths.** Any column border can be dragged: the widths of the columns at the border change, and the right edge of the last column always stays at the window edge. The border goes on through a column that is already at its minimum width: the width is given up by the following columns on that side of the border — in order, each down to its minimum, — and all the freed space goes to the column on the side you are dragging towards; when there is nobody left to shrink, the border stops. The widths are saved in the settings and restored on the next launch. When the window is enlarged, the first to grow is the column with the most clipped characters; when the whole text is visible in every column — they all grow proportionally. There is no empty space on the right and no horizontal scrollbar at the bottom.
- **Copying with a right-click.** On a row — "Copy text: …" copies the row under the cursor (all the columns joined with " | "). On the table header — copy the headers of all the columns or "Copy header and chat list" (the header + all the chats of the current filter; hidden ones are not included).

## 6. Export formats and the options matrix

- **"Format: MD TXT JSON HTML"** — which formats to make in an export series. Several can be ticked: every selected chat will be written in every ticked format.
- **"Export options"** — a matrix of checkboxes: four columns (MD, TXT, JSON, HTML), each format with its own set. The rows:
  - "Copy chat files" — in all four formats, off by default (section 8);
  - "Include tool calls" — blocks of calls with their results; under the row, the "Max result length, chars" field;
  - "Intermediate replies" — the model's reasoning and progress text between tool calls;
  - "Show service files" — AutoClaw only: "Other files:" blocks with the scripts and drafts created along the way (the delivered files — the "Ready to download:" block — are always shown, like the user's attachments);
  - "UTF-8 Byte Order Mark" — a BOM in the MD and TXT files (useful for the old Notepad); in JSON and HTML the cell is grey — there is never a BOM there;
  - "Current context only" — ZCode only (see below).

  A grey cell means "not applicable". After an upgrade from a previous version, the HTML column is set the same way as MD: the export result does not change until you move the HTML checkboxes yourself.
- **Truncating a tool result.** The "Max result length, chars" field is a shared limit for all four columns (1000 by default); the field is active when the "Include tool calls" checkbox is on in at least one format. The limit truncates both the call and the result; the cut point is marked "… (truncated, N total)". 0 means no limit: tool calls and results are printed in full, without the mark (an empty field becomes 0 when it loses focus too).
- **"Current context only".** The slice of the chat that the model sees right now: everything up to the last auto-compaction is replaced with a machine-made summary ("Compacted-history summary"), the live tail remains; service messages are added — invisible in the chat window but present in the context. In the normal mode, the auto-compaction boundaries are only marked.
- **"Preset: model's current context".** One click sets a ready-made set in all four columns: current context on, tools on, replies off, limit 10000.

## 7. Export to one file

- The "Write to one file" checkbox is in the second row of actions.
- While the pack is being written, the status line shows the progress by chats: "Exporting: 0 of 1 (10 of 120)…" — before the brackets, the output files; in the brackets, how many chats are already gathered into the pack out of the whole number.
- Off — every selected chat is written to its own file. On — all the selected chats are packed into ONE file of every ticked format (the names `AC-ALL-…` / `ZC-ALL-…`; inside — the heading "Selected ZCode chats …" and only the selected chats). "Select all" + the checkbox — all the chats of the mode in one file.
- No ticked chats or formats — the red hint "Tick at least one chat and one format."
- For HTML, the checkbox gives not one file but a folder with a shared table of contents — section 9.

## 8. "Copy chat files"

- A checkbox in the "Export options" matrix, its own in every format (MD, TXT, JSON, HTML); off by default — without it, the export is the same as before.
- **What is copied:** the user's attachments to their messages — files, images and pasted images; the files created by the model: in AutoClaw — from the "Ready to download" block, in ZCode — the ones written by the Write and Edit tools (in a ZCode file, under the turn's text — the "Created by the model:" block). AutoClaw's "Other files" and the images the model looked at with tools are not copied.
- **Where:** the "<chat name>.files" folder next to the chat file; the names are the same as the originals; when names coincide but the contents differ — the suffix " (2)", " (3)"; an empty folder is not created. The "Write to one file" pack collects the copies into one "<pack name>.files" folder with a subfolder for every chat; the links in the pack are relative.
- **One copy per series.** When one chat is exported to several formats, the copies are made once — with the first format whose checkbox is on; all the format headers carry the same line "Chat files: copied N, unavailable M".
- **The file is not on the disk:** in ZCode, if the database holds a full copy of the attachment's text, the copy is created from the database; otherwise there is no copy, and the attachment line carries the mark "file unavailable". A file larger than 10 MB is not copied — the mark "file skipped: it is larger than 10 MB". Reading and copying work with paths longer than 260 characters too.
- A pasted image without a file name (ZCode) gets a name from the chat title; in the attachment line it stands in brackets after the former name.
- **What the links to the copy look like:** in MD, the attachment name becomes a link to the copy; in TXT, the path to the copy is added to the attachment line (in quotes); in JSON, a copied attachment gets the `copy_path` field (the files' contents are not embedded in JSON); in HTML, an image opens in a new tab, a text file — on the viewer page "<name>.viewer.html" next to the copy (the text inside, no scripts), other files — with a link.

## 9. HTML format

- Every chat gets a `.html` file with the same name as its MD file, next to it. The content is the same as in MD; the settings — from the HTML column of its own in the matrix.
- The file opens on any device without the program — read it on a phone or a tablet, forward it as one file. At the top — "Contents": a click on a turn opens it at the right place; after the turn line, the beginning of the request text goes in grey (up to 240 characters).
- Human prompts (and the entries under unfolded prompts) are highlighted with a background slightly darker than the page — human turns are easier to spot. The text is formatted as in the chat window: numbered lists, italics, bold, strikethrough, code. A bare site address (`http://` or `https://`) in the chat text is a link.
- Printing to PDF — from the browser (Ctrl+P, "Save as PDF"): the browser offers a PDF name equal to the file name; the table of contents is printed, and the tool blocks are printed with their headings.
- For HTML, the "Write to one file" checkbox makes not one file but a folder: inside — the files of all the selected chats (without project subfolders), next to the folder — the "<folder name>.html" file, a shared table of contents: the chat title is a link to its file, below — the chat's own table of contents.
- At the top of the shared table of contents there is the "Open links in a new tab" checkbox (on): a plain click on a chat title or a turn line opens a new tab and switches to it at once; off — opens in the same tab. A click with Ctrl or the middle button is opened by the browser in a background tab, as always.
- There are no scripts in the HTML files — the checkbox works with style sheets alone.

## 10. Output folder

- "Export folder" — choose the parent output folder; next to it — the path field. By default it is the folder with the exe.
- Inside it, a "ZCode Chats" or "AutoClaw Chats" subfolder is created; the chats of projects are arranged into project folders (in AutoClaw — by workspaces); chats without a project — in the root of the subfolder.
- "Open export folder" opens it in Explorer, after an export — with the last file selected. A wrong path — the red status "Invalid export folder"; after you choose the right folder, the error is removed.
- Files are never overwritten: exporting the same chat again gives the suffix ` (1)`, ` (2)`…

## 11. Export and "Stop export"

- "Export selected chats" — a series: the ticked chats × the ticked formats, with the progress "Exporting: k of N…"; with the "Write to one file" checkbox — also the chats of the pack in brackets: "Exporting: 0 of 1 (10 of 120)…". An error in one chat does not stop the others; at the end — "Done: N file(s), M failed", and if there were errors — the "Export errors (N):" window with copyable text.
- During an export the button stays active: if the export is still running after 3 seconds, it turns into "Stop export". A click stops the export — even when it has looped and cannot finish by itself; the unfinished file is deleted. The button returns to its usual label at once, and the status line shows "Export stopped: N file(s) of M, K failed".
- If the stuck worker thread could not be stopped — the warning window "Export stopped, but the stuck worker thread could not be stopped — restart the program".
- If the window is closed during an export, the program asks: "An export is still running. Interrupt and exit?"
- Loading the list and importing the database go on as before (the button is grey for that time).

## 12. Language and language files

- **"Language:"** — the choice of language; it changes instantly and is remembered. The window language is also the language of the labels in the exported files.
- **Files.** `lang_russian.1`, `lang_english.2`, `lang_chinese.3` next to the exe are a single JSON: the first key, "_version": 3 (the format number), the second, "lang_name" — a short name for the "Language:" field; then the texts (the `exp_*` keys — export file labels) and the formatting of numbers and words (the `fmt_*` keys). It is edited as text in any editor (UTF-8); "// …" comments are allowed. The file name is any name starting with "lang"; the extension is the language number (`.1`, `.2`, `.3`).
- **Your own language.** Put your own file with any number — the program does not know which language it shows: the "Language:" field holds the name from `lang_name`; identical names are told apart by the number ("ru 1", "ru 2").
- **Formatting of numbers and words** — in the file too: the thousands and decimal separators, the letters "K"/"M", time units, word forms ("token / tokens"), header line templates.
- **What is missing from the file** is taken from the built-in English. That is why your own file from a previous version stays whole, and the new labels in it will be in English; to get them in your language, put the new factory files next to the program.
- **A broken file** — one that cannot be read or parsed: not JSON, a foreign "_version", a value that is not a string, no "lang_name". A message about every broken file appears in the status line at startup: "Language file … is damaged: … — built-in languages are used"; a file newer than the program — "Language file … is newer than the program — it is not used". Two files with one number: the first in alphabetical order is read, and about the second — the message "Two language files have number N: … is read, … is skipped".
- **Which languages are in the field.** Only those with a whole file next to the program. The language from the settings is gone (the file is broken, newer than the program or deleted) — the first whole one by number is taken; there are no whole files at all — the window and all the messages are in the built-in English. A file was added or fixed while the program is running — just open the "Language:" field (the list is read anew). The number in the settings does not change: fix the file — the language returns at the next startup.
- **Old files** are read as they are (versions 1 and 2, plain JSON without "_version"); what is missing in them comes from the built-in English. The former `lang_ru.cfg` and the like are renamed by the program itself to `lang_ru.1`, `lang_en.2`, `lang_zh.3`.
- Strings longer than 500 characters are cut, as the yellow mark "Too long strings in file: …" says.

## 13. The database paths file `db_profiles.cfg`

- **What it is.** JSON (UTF-8 with BOM) next to the exe: the standard places of the AutoClaw and ZCode databases, the composition of the files of each database (including `-wal`/`-shm` and the second ZCode database) and the application versions the paths were verified with. In the factory file, the explanations are in the `_about` and `_substitutions` keys; "// …" comments are allowed.
- **What for.** If AutoClaw/ZCode moves its database — fix the paths in this file with a text editor; there is no need to replace the exe. The program reads the file at startup and never overwrites a whole file.
- **Substitutions in paths:** `%VARIABLES%` of the environment (for example `%APPDATA%`), `~` — the user's home folder, `*` — any folder name in that place. The order of the paths does not matter: the freshest database is taken.
- **No file** — the program reports it and writes the factory one ("db_profiles.cfg not found — the factory database-paths file has been written next to the program."). **The file is broken** — the broken one is saved as `db_profiles.cfg.err`, and the factory one is written anew.
- **No database file** — the error 'Database not found — set the path in the "SQL database" field.': point at the file with the "Master database path" button.

## 14. Status line and copying text

- The status line at the bottom: green — success and information, yellow — a warning, red — an error. Examples: "Conversations: 48 · copy of 23.11.2026 13:08", "Loading conversation list…", "Done: N file(s), M failed".
- The status text is copied with Ctrl+C or a right-click ("Copy"); when the status is empty, Ctrl+C copies the window title.
- **Right-click.** Input fields: "Copy", "Paste", "Cut", "Select all" — with no selection, they act on the whole text of the field. Any element of the window (a button, a checkbox, a label): "Copy text: …". A table row — the one under the click; the table header — all the columns; an empty spot of the window — the window title; the status line — its text.
- Custom dialogs (questions, warnings, errors): the text sits in a text field — selected with the mouse, copied with Ctrl+C or a right-click. The "Export errors" window has copyable text too.
- **Keys in input fields** (chat search, database path, output folder, tool length limit): Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A and Ctrl+Z work in any keyboard layout — Russian too; Ctrl+Z undoes typing and pasting.
- "Vadim R.M. - Donate" (the right corner of the actions row) — the author's support page; "Vadim R.M. - vmgames.com" — the author's site (https://www.vmgames.com/).

## 15. Exported files

- **Names:** `AC-YYYY-MM-DD name.ext` / `ZC-YYYY-MM-DD name.ext`.
- **Header** (md/txt/json): "Harness core: …" (the version of the built-in ZCode core) or "Harness: AutoClaw"; Project and Chat — in straight double quotes, Project: "...", Chat: "..." (an empty project — "Project: —"; the file title and the JSON fields — without quotes); Type; Session; Directory (ZCode); Created/Updated; "Messages: N / M (requests/answers)"; Files: in AutoClaw — "N attached, M ready to download", in ZCode — "N attached, M created by model"; Models — each model name with its context and output limit (see "Model name at an answer"); "Chat context: … tokens (X%/window)" — the share of the model's real window for this chat: in ZCode the window is taken from ZCode's own catalog of plans and models (with personal settings), in AutoClaw — from the chat database; if the window cannot be found — the share is not printed; "Auto-compact at: …"; "Total spent"; with copying on — "Chat files: copied N, unavailable M"; the exporter line.
- **Body:** turns "You — date" → the request text → "📎 Attached:" → tool calls → answers with their author and time. In AutoClaw, after the answers — "📄 Ready to download:" and, with the option on, "🗂 Other files:". In ZCode, with file copying on, under the turn's text — the "Created by the model:" block.
- **Model name at an answer** (md/txt/html): every answer carries the model name with its parameters: "GLM-5.3 Max (context 500K, output limit 128K)"; the same caption — in the "Models:" line of the header. The limits depend on the plan: the exporter takes the plan and the model of every answer from the chat database and finds them in ZCode's catalog of plans and models. Only one parameter is known — only it is printed ("GLM-5.3-Flash (context 1M)"), none — the name without brackets. In AutoClaw, the context window of the job is printed from the database (there is no output limit there), and one model can have different windows within a chat. In an old language file without the new lines, the caption comes out in English words — how to add them, see section 12.
- **Cancelled turns** of ZCode are printed in their place with the mark "Turn cancelled: the message was edited, the model does not see this text"; in the "Current context only" mode they are absent.
- **A prompt from pasted text.** If the prompt is empty and a text file is attached to it as a paste (`pasted-text-….txt`), the export prints the full text of this file, with the note 'Prompt unfolded from attachment: "file name"' under it — in TXT on the next line, in Markdown and HTML as a separate italic paragraph. If the file is not on the disk — the text is taken from the database, and the note says so; if the database holds only the beginning, or there is no text at all — the note says that too. In JSON: `request.text` — the file text, `request.unfolded_from` — the attachment name, `request.unfolded_partial: true` — the text is incomplete. Long files attached to an empty prompt through the workspace attachments panel in AutoClaw are unfolded in the same way.
- **TXT:** the text is formatted as in the chat window (lists, highlights, code — in blocks); a line is at most 120 characters long — a longer one is wrapped after a space or one of the characters ". ; … ! ?" or a dash; the rule is the same for the header, the text, tables, code, single chats and the "Write to one file" pack.
- **JSON:** `session` (the same header) + `turns[]` with `request/attachments/answers/tools/narration` — a turn carries the numeric fields `context_window` and `max_output_tokens` (the model limits, when known); with file copying on — the keys `files_chat_copied` and `files_chat_unavailable`, in ZCode also `files_created`.

## 16. Deleted chats: practical scenarios

1. **You have just deleted a chat, the programs are still open** — run the exporter without closing ZCode/AutoClaw: the local database copy still holds the chat "alive", and it shows in the list as an ordinary one.
2. **The copy has already been refreshed, the chat is gone** — turn on "Show hidden chats": in the database the chat usually remains with the deletion mark and is visible with the type `del`; it is exported like any other.
3. **The deletion was long ago, the copy has been refreshed many times** — fewer chances: open the `ZCodeData` (`AutoClawData`) folder next to the exe; it holds three previous versions of the database (`.bak1` — the freshest of the old ones). Close the exporter, rename the current `db.sqlite` (`runtime.sqlite`), and give that name to the file from `.bak1` — and the chat is in the list again (hidden, `del`). That is why it is useful to refresh the copy at the end of the working day: three nights of backups in your pocket.

## 17. Known peculiarities

- The database schemas are internal: after a major AutoClaw/ZCode update the program may report missing tables or columns ("… the application may have been updated") — it does not spoil the data, and the configs are edited as text.
- The "Tok" column in ZCode is the size of the last request (the whole context), in AutoClaw — the context of the last completed turn.
- The context share in the "Chat context" line (X%/window) is printed when the program knows the model's window for this chat; for the others — only the number of tokens.
- An export "to one file" with tools on can be very large.
- ZCode project names are taken from `tasks-index.sqlite`; without it, the chats are grouped without names.
- HTML and TXT format the text the way the chat window does; MD and JSON keep the message's original text.
