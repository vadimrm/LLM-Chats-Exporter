# What's new in ver. 2.38 compared with 2.00

**English** · [Русский](CHANGES.ru.md) · [中文](CHANGES.zh.md)

Since version 2.00, 37 intermediate versions have been made (34 betas — 2.01b–2.34b — and three RC builds — 2.35rc, 2.36rc and 2.38rc).
First come two short lists, followed by the details by version.

## New features

1. **ZCode service insertions as short clear lines** (2.19b): code comments, file references and interactive blocks are printed briefly in MD and TXT — "Code comments (N): …", "File: path", "Interactive block: path".
2. **The GLM-5.4 model** (2.19b):
   in the AutoClaw export header — the name "GLM-5.4" and its context window.
3. **Comments in language files and in the database paths file** (2.20b):
   "// …" notes are skipped by the program.
4. **Database paths file: the AutoClaw and ZCode versions it was verified with** (2.20b): the `validated_with_old` and `validated_with_last` keys; a file of the former format is treated as damaged — replace it with the factory one.
5. **Turn numbers in MD and TXT — only for real turns** (2.21b):
   a compaction summary takes no number.
6. **Requests made while the program is busy are not lost** (2.21b): pressing "Update SQL database" during an export is carried out after it ends.
7. **A warning about a changed database** (2.22b):
   after an AutoClaw/ZCode update the program warns about missing tables and columns.
8. **Free column widths in the chat list** (2.22b): column borders are dragged with the mouse, the list scales together with the window.
9. **Cancelled ZCode turns — with a mark** (2.23b):
   they are printed in their place with an explanation, live turns — in a row.
10. **HTML — the fourth export format** (2.24b): a page for the browser with a "Contents" section; "Write to one file" gives a folder with a shared table of contents.
11. **Range selection of chats with Shift and the color of the selected chats** (2.25b).
12. **Language files of the new format — any language of your own** (2.25b–2.28b): all the texts of the window and the exports — in one file `lang*.1`, `lang*.2`, `lang*.3`; the formatting of numbers and words is taken from the file too.
13. **The "Open links in a new tab" checkbox in the shared HTML table of contents** (2.29b).
14. **A prompt from pasted text is unfolded in the export** (2.30b — ZCode, 2.31b — AutoClaw): a prompt that the application collapsed into a pasted-text file is printed in full with a note.
15. **A TXT line is at most 120 characters long** (2.30b).
16. **"Stop export"** (2.30b): the series stops at any moment — even when an export has looped.
17. **The fourth column of checkboxes — HTML** (2.30b):
    HTML has got its own checkboxes in the "Export options" matrix.
18. **"Copy chat files"** (2.31b; extensions — 2.32b, 2.33b): attachments and files created by the model are copied to the "<chat name>.files" folder.
19. **Human prompts are highlighted with a background in HTML** (2.31b and 2.32b).
20. **A bare site address in the chat text — a link in HTML** (2.32b).
21. **Ctrl+Z undo in input fields** (2.34b).
22. **Chat list columns: when the window is enlarged, the most clipped column grows first** (2.35rc).
23. **Column widths are remembered; dragging a border changes only the neighboring columns** (2.36rc).
24. **A column border drags on through columns at their minimum width** (2.38rc): the border moves on, and the width is given up by the following columns — in order, each down to its minimum (before, the border stopped at the first column that could not shrink).
25. **Tool length limit 0 — no limit** (2.38rc):
    "0" in the "Max result length, chars" field is a synonym for infinity — tool calls and results get into the export in full.
26. **Progress of the "Write to one file" pack — by chats** (2.38rc):
    the status line shows "Exporting: 0 of 1 (10 of 120)…" — in brackets, how many chats are already gathered into the pack.
27. **The model's limits next to its name in the export** (2.38rc):
    "GLM-5.3 Max (context 500K, output limit 128K)" — at every answer and in the "Models:" line of the header. The parameters are correct only when the exporter has access to ZCode's additional files outside the SQL database. The context window and the output limit are taken from ZCode's catalog of plans and models (ZCode downloads it itself; personal settings are taken into account) — by the plan and model of each answer; they cannot be taken from the SQL database alone. If the program has not found this information, the parameters are not printed.

## Fixes

1. (2.12b) AutoClaw: a file that is not an SQLite database — a clear message instead of a system error.
2. (2.12b) The tool length limit: the default value was different in two places.
3. (2.12b) ZCode: a foreign file pointed at as the database was copied to the temp folder whole and stayed there forever.
4. (2.13b) A code block's service mark appeared in the chat text.
5. (2.13b) Dates before 1970 and in the far future caused a time error on Windows.
6. (2.13b) A reserved Windows name (for example `CON`) as a project subfolder prevented the file from being written.
7. (2.14b) Windows line endings in the chat text were printed doubled.
8. (2.14b) NUL characters got into MD and TXT.
9. (2.14b) AutoClaw: the "Type" line of the header was in Russian in the English and Chinese exports.
10. (2.14b) Russian "симв." and "файл" occurred in the English and Chinese exports.
11. (2.16b — AutoClaw, 2.17b — ZCode) The "not a database" message before the first export was not in the interface language.
12. (2.19b) A chat where a task ran without the owner was marked "auto" and hidden behind "Show hidden chats".
13. (2.19b) The ZCode "Chat context" was counted from a service request (the chat title) instead of the last turn.
14. (2.19b) Markdown: consecutive user messages were printed as large headings.
15. (2.22b) A rare program error after a "minimal" database import.
16. (2.25b) The links of the shared HTML table of contents led to a non-existent file.
17. (2.26b) The export in English and Chinese came out in Russian.
18. (2.26b) The selected language was reset to Russian after a restart.
19. (2.27b) The "Language" field was empty without language files.
20. (2.28b) HTML with a "foreign" language — an empty table of contents.
21. (2.29b) The button in the export errors window was "copy" in all languages; part of the window's messages was in Russian only.
22. (2.29b) A broken language file was silent, the next whole file disappeared from the "Language" field, and the selection was reset to Russian.
23. (2.29b) The "HTML" checkbox slid to the right when the window was enlarged; there was empty space on the right of the chat list and a scrollbar at the bottom.
24. (2.29b) Selection with Shift erased the previous chat ticks.
25. (2.30b) Export to HTML hung on some chats: the progress went on without end.
26. (2.30b) ZCode: a turn with an attachment and an empty prompt disappeared from the export.
27. (2.30b) ZCode's service inserts in the "intermediate replies" were left verbatim.
28. (2.30b) Language files: a file without part of the labels was considered broken; about two files with one number the program was silent; an old file was not renamed.
29. (2.31b) The chat list was not redrawn while dragging the window's inner frame.
30. (2.31b) A collapsed prompt was not unfolded in the export (ZCode and AutoClaw).
31. (2.32b) Copies of chat files were duplicated with " (1)", " (2)" in every format; files created by the model in AutoClaw were not copied.
32. (2.32b) Reading and copying attachments did not work with paths longer than 260 characters.
33. (2.32b) HTML: two human prompts in a row merged into one block; the "Open links in a new tab" checkbox worked the other way round.
34. (2.33b) HTML and TXT formatted the text more poorly than the chat window: a slash before a character was visible in the export ("1\." instead of "1.").
35. (2.34b) The Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A hotkeys did not work in input fields with the Russian keyboard layout.
36. (2.34b) Headers of exports: zeros in the number of files were hidden ("Files: —"), in ZCode there was no second number.
37. (2.35rc) The window did not shrink vertically; on the first launch without settings, the window was larger than needed.
38. (2.35rc) Languages without a language file remained available in the "Language" field.
39. (2.36rc) When the window was enlarged, the "Updated" column grew first instead of the most clipped ones.
40. (2.38rc) Export header: the project name and the chat name — in straight double quotes: Project: "...", Chat: "...".
41. (2.38rc) The "write to one file" checkbox was in lowercase — now "Write to one file".
42. (2.38rc) ZCode: the context share in the header was counted from 1M for all GLM models, although the window of one and the same model depends on the plan; now the real window of the chat is taken — "(15.0%/500K)" instead of "(7.5%/1M)". The same condition as in item 27 of the features list.

## Details by version

### 2.01b–2.11b — preparing the code

A rebuild of the code (refactoring): the program's behavior for the user did not change.

### 2.12b–2.14b — rare errors in the export

- **Not a database.** AutoClaw: if the pointed file is not an SQLite database — a clear message instead of a system error.
- **The tool length limit.** The default value became the same in all places.
- **A foreign file as the ZCode database.** Such a file is no longer copied to the temp folder.
- **The chat text.** A code block's service mark, Windows line endings and NUL characters no longer get into MD and TXT.
- **Dates.** Dates before 1970 and in the far future do not cause a time error on Windows.
- **A project subfolder.** A reserved Windows name (for example `CON`) no longer prevents the file from being written.
- **Labels in three languages.** In AutoClaw the "Type" line of the header is in the interface language; in English and Chinese there are no Russian "симв." and "файл".

### 2.15b–2.18b — a rebuild inside

- The "not a database" message before the first export — in the interface language (2.16b — AutoClaw, 2.17b — ZCode).
- The rest — an internal rebuild of the code: a single options table (2.15b), turn records (2.16b, 2.17b), the window split into zones (2.18b). By the round log, there are no other changes here visible to the user.

### 2.19b–2.21b — ZCode insertions, settings files, the chat list and the busy state

- **ZCode service insertions.** ZCode marks code comments, file references and interactive blocks in the chat text with service insertions (`::code-comment{…}`, `::zcode-file-citation{…}`, `::visualize{…}`). In MD and TXT they are printed as short lines: "Code comments (N): file:start–end; …", "File: path", "Interactive block: path" — when the "Include tool calls" checkbox is off; with it on — verbatim. Text inside code blocks is not touched; JSON did not change.
- **The GLM-5.4 model.** AutoClaw answers with the internal name `zai_glm-x-preview` are printed as "GLM-5.4" in the header and at the answers; the context window is the same as GLM-5.3's.
- **Comments in settings files.** In language files and in the database paths file `db_profiles.cfg` you can leave notes — a whole line or the end of a line, after "//": the program skips them ("https://…" addresses in quotes stay intact). In `ExportChat.cfg` comments are not kept — the program rewrites this file at every saving of the settings.
- **The database paths file of the new format.** `db_profiles.cfg` has two mandatory keys — `validated_with_old` and `validated_with_last`: the oldest and the latest AutoClaw and ZCode versions the database paths and formats were verified with. A file of the former format (written by the program before 2.20b) is treated as damaged: it is saved as `db_profiles.cfg.err`, the factory file is written next to it, the status line warns — enter your paths into the new file.
- **Chat context.** In ZCode, the "Chat context" in the header is counted from the last turn, not from the service request with the chat title.
- **The chat of a task without the owner** ("auto") — an ordinary one, not hidden: it is not hidden behind "Show hidden chats".
- **Markdown.** Consecutive user messages are printed as messages, not as large headings.
- **Turn numbers.** A compaction summary is not counted as a turn: in MD and TXT only real turns are numbered (the first real one is "1."), in JSON the numbering is the same.
- **Requests while busy.** If "Update SQL database" is pressed while the program is busy (2.21b), the status answers "The program is busy — wait until it finishes; the list will refresh by itself", and the request is carried out afterwards.

### 2.22b — reliability and the list window

- **A warning about a changed database.** The program compares the database's structure with the expected one at every opening of the database and reading of the ZCode index and warns about what is missing: a yellow status line, the "⚠ …" mark in the MD and TXT headers, the `warnings` field in JSON. The data is not spoiled.
- **The columns of the list window.** A free width of any column, scaling together with the window, a minimum of 24 pixels.
- A rare program error after a "minimal" database import is fixed.

### 2.23b — cancelled ZCode turns

- **Cancelled turns — with a mark.** Cancelled ZCode turns are printed in their place with the mark "Turn cancelled: the message was edited, the model does not see this text", without a number; live turns — in a row. In JSON a turn has the sign; in the "Current context only" mode they are absent.

### 2.24b — HTML: the format is connected

- **HTML — the fourth format.** The "HTML" checkbox next to MD, TXT, JSON; the `.html` file lies next to the MD file. The "Write to one file" checkbox for HTML — a folder with the chat files and a shared table of contents "<folder name>.html". MD, TXT, JSON did not change.

### 2.25b — the shared table of contents, the list window, language files

- **The links of the shared table of contents.** The links got the folder name: in a real export with the "Write to one file" checkbox, clicks on them no longer give "file not found"; the characters "#" and "%" in chat titles are encoded.
- **Range selection with Shift and the color of the selected.** The selected chats are light blue; a Shift-click ticks a range.
- **Columns.** Toggling "Show hidden chats" no longer recalculates the list row by row.
- **Language files lang.1, lang.2, lang.3.** The new format: the format number and a short language name in the first lines; the former `lang_ru.cfg` and the like are renamed by the program itself. About a broken language file the program reports in the status line, not with a dialog.

### 2.26b — the export language

- The export in English and Chinese comes out in its own language (before — in Russian); in AutoClaw in Russian the "Messages" line is in Russian.
- The selected language survives a restart.

### 2.27b — any language of your own

- A language file is a single JSON; the engines are passed the file number, so any language can be used. The "Language" field does not stay empty without language files.

### 2.28b — the formatting of numbers and words from the file

- The formatting of numbers and words (the `fmt_*` keys) is taken from the language file.
- The language file names are `lang*.1`, `lang*.2`, `lang*.3` (the factory ones — `lang_russian.1`, `lang_english.2`, `lang_chinese.3`); the same name in the "Language" field is told apart by the number ("ru 1", "ru 2").
- HTML in a "foreign" language — with a table of contents.

### 2.29b — the list window and language files

- **The "Open links in a new tab" checkbox** in the shared table of contents of the HTML folder (on): a click on a chat title or a turn line opens a new tab.
- **The chat list.** The columns take up the whole window width — without empty space on the right and a scrollbar at the bottom; the "HTML" checkbox stands right next to "JSON"; the "Tok" column abbreviates the number in the interface language ("912K" in English and Chinese, "912К" in Russian).
- **Selection with Shift** no longer erases the previous ticks.
- **The shared table of contents.** The beginning of the request text is read up to the first structural line: an empty line in a request no longer cuts the text off.
- **Language files — format version 3.** A message in the status line about every broken file (with the file number); if the file of the current language is broken or missing, the window opens in the built-in English, and the saved language number does not change: fix the file — the language returns by itself. A version 2 file is read as an old one.
- **Export in any language.** The fork line, a chat without a title, the word "file" at an attachment without a name and the "LLM" label are taken from the language file.
- The button in the export errors window is labeled "Copy"; the messages "all in one file", "unknown job type" and the database import errors are in the interface language.

### 2.30b — "Stop export", the HTML column, pasted text

- **"Stop export".** During an export the "Export selected chats" button stays active; if the export is still running after 3 seconds, it turns into "Stop export". A click stops the series — a looped one too; the unfinished file is deleted, and the status line shows "Export stopped: N file(s) of M, K failed". If the stuck worker thread could not be stopped — a warning window asking to restart the program.
- **The fourth column of checkboxes — HTML** in the "Export options"; after the update it equals the MD column. The "Max result length, chars" field and the "Preset: model's current context" button act on all four columns. The "Copy chat files" row appeared in the matrix (grey for the time being).
- **A prompt from pasted text (ZCode).** If the prompt is empty and a pasted-text file is attached to it, the export prints the full text of the file with the note "Prompt unfolded from attachment: …". If the file is not on the disk — the text is taken from the database. It works in all the formats, in the "Write to one file" packs and in the "Current context only" mode.
- **TXT: a line is at most 120 characters long.** A longer line is wrapped after a space or one of the characters ". ; … ! ?" or a dash; the rule is the same for the whole file.
- **Language files.** A file without part of the labels is no longer broken: the missing labels are taken from the built-in English, so your own files from previous versions stay whole. Only a file that cannot be read or parsed is broken. The message about a broken file comes right at startup; about two files with one number — a message too.
- **Fixes.** Export to HTML does not hang on chats with lines that look like the beginning of a table; a ZCode turn with an attachment and an empty prompt does not disappear from the export; ZCode's service inserts in the "intermediate replies" are replaced with short lines; an old language file of the two-line format is renamed at startup.

### 2.31b — "Copy chat files"

- **"Copy chat files"** (off by default): the user's attachments — files, images and pasted images — are copied to the "<chat name>.files" folder next to the export, in all the formats. In the "Write to one file" pack — one "<pack name>.files" folder with a subfolder for every chat.
- **HTML:** human prompts are highlighted with a slightly darker background.
- **A collapsed prompt** is unfolded in the export in both applications: in AutoClaw, the unfolding appeared.
- The chat list is redrawn while dragging the window's inner frame.

### 2.32b — chat files and HTML

- **Copying chat files:** the AutoClaw files created by the model from the "Ready to download" block are added; a ZCode attachment that is not on the disk is copied from the database if the database holds a full copy of the text. The copies are made once per series of formats; reading and copying work with paths longer than 260 characters.
- **HTML:** the background of human prompts has more contrast; a bare `http://` or `https://` address in the chat text — a link in a new tab; two prompts in a row — two blocks.
- **Fixes.** The note about an unfolded prompt in MD and HTML without "_" literals; a click with Shift only adds ticks; the "Open links in a new tab" checkbox works as its label says; a language file without a version line — an error with a message; an unfolded pasted-text prompt is not printed as an attachment line; dragging the inner frame recalculates the columns at once.

### 2.33b — files created by ZCode and text "as in the window"

- **"Copy chat files" in ZCode** copies the files created by the Write and Edit tools too; in a ZCode file, under the turn's text — the "Created by the model:" block.
- **Text as in the chat window:** HTML and TXT format the text the same way as the ZCode chat window — the item "2)" is shown with the number "2.", italics, bold, strikethrough and code work; a character after a slash ("\.", "\*") is shown literally.
- **The header of a series of formats:** when one chat is exported to several formats with copying, all the headers carry the same line "Chat files: copied N, unavailable M"; there are no detailed lines about an unread attachment in the header.
- A click with Shift ticks all the chats from the chat with the cursor to the clicked one, both included; in TXT the path of the copy is in quotes.
- The messages about the language file are the final wording: a broken file is named with its name and reason; a file newer than the program — a separate message.

### 2.34b — input fields and headers

- **Ctrl+Z undo** in the window's input fields (chat search, database path, output folder, tool limit).
- **Input field hotkeys** work in the Russian keyboard layout too: Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A, Ctrl+Z.
- **Export headers** — the same rules for the numbers of files in all the formats: zeros are not hidden ("Files: 0 attached, 0 ready to download"); in ZCode the second number is the files created by the model. In JSON with copying on — the keys `files_chat_copied` and `files_chat_unavailable`, in ZCode also `files_created`.
- HTML: the item number of a separate list is as in the chat window ("2.", not "1.").

### 2.35rc — the program window

- **The chat list columns** grow by the number of hidden characters when the window is enlarged: the added width goes to the column where the most text does not fit.
- **The "Language" field:** only the languages with a whole language file next to the program. A file was added or fixed while the program is running — the list is updated when the field is opened.
- The window shrinks vertically to the limit at which all the elements are visible; the first launch without settings files — a window of the minimum size.

### 2.36rc — column widths

- The width of every column is saved in the settings and restored on the next launch; if the window does not fit — the widths shrink proportionally.
- When the border between columns is moved, only the two neighboring ones change their widths; the right border of the rightmost column is always at the window edge.
- When the window is enlarged, the first to grow is the column with the largest number of invisible characters.

### 2.37 — a build that was not published

- Against 2.36rc, only the program title changed — "Z.ai Chats Exporter by Vadim R.M. ver. 2.37 - AutoClaw and ZCode chat export". A build with this number never came out; in 2.38 it is the same title — with the number 2.38.

### 2.38rc — export header, model limits, border dragging

- **Border dragging through columns at their minimum width.** Drag to the left — the left column is already at its minimum width, the next one to the left shrinks, and so on; to the right — the same with the columns on the right; when there is nobody left to shrink, the border stops. The sum of the widths does not change, the right edge of the last column is always at the window edge, the widths are saved in the settings.
- **The real context window in the ZCode header.** The context share is counted from the real window of the model of this chat and prints the window itself: "Chat context: 75,052 tokens (15.0%/500K)" — before, the same chat was printed as "(7.5%/1M)". The window of one and the same model depends on the account's plan, while the exporter took it from its own "model name → window" table, where all GLM models had 1M. Now the exporter reads the same catalog of plans and models as ZCode itself (ZCode downloads it from its own server; personal settings are taken into account too) and repeats the chain of its rules — so the window is real for every chat, even one that has never been compacted; for a compacted chat, the result is cross-checked with the auto-compaction threshold recorded in its compactions. If the window cannot be found — the share is not printed.
- **Quotes in the header** (both modes, md, txt and html): the project name and the chat name are printed in straight double quotes — Project: "...", Chat: "..."; the file title and the JSON fields — as before, without quotes. An empty project is printed as before — "Project: —"; a quote inside a name is doubled.
- **Tool length limit 0 — no limit.** The value 0 in the "Max result length, chars" field (an empty field becomes 0 when it loses focus too) — tool calls and results are printed in full, without the "truncated" mark; in JSON the `output` field is not cut. Before, 0 cut everything — only the mark remained.
- **Progress of the pack by chats.** With the "Write to one file" checkbox there is one output file per format, and the status line used to show "Exporting: 0 of 1…" for a long time. Now the brackets show the progress by the chats of the pack: "Exporting: 0 of 1 (10 of 120)…" — 0 of 1 is the output files, 10 of 120 is how many chats are already gathered into the pack. Both modes, all four formats (for HTML — the pack folder).
- **The "Write to one file" checkbox** — with a capital letter; before it was in lowercase ("write to one file") as a continuation of the export button label.
- **Language files:** four new keys — the captions of the model limits (`fmt_model_ctx`, `fmt_model_out`, `fmt_model_limits`) and the pack progress line (`status_batch_pack`), 215 keys in all (there were 211); the context line of the header got a window field. An old language file works without the new keys too: the missing words come out from the built-in English — "(context 500K, output limit 128K)", and the pack progress in brackets comes out as "(10 of 120)"; to have everything in your own language, carry the four new lines over from the new factory file.
