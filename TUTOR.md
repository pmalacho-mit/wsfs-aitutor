# The tutor

The tutor answers in the chat panel beside the student's workspace. A
question carries the chat so far, and says where the student is: their
files, and which are on their screen (`backend/llms/tutor/screen.py`). The
tutor reads what is in them with its tools, but for small whiteboards and
documents, which go with the question whole. The model answers in up to
twelve rounds of tool calls (`MOST_TOOL_ROUNDS` in `tutor.py`), then in
words.

## One tutor

There is one tutor. Code, a whiteboard, a deck or a reading: every question
is answered by the same tutor, briefed in the same order
(`backend/llms/tutor/briefing.py`):

1. what every tutor is (`SYSTEM` in `tutor.py`): neutral, with no subject
   and no way of teaching of its own;
2. its **kits** (`kit.py`), each a few paragraphs and the tools that go with
   them:
   - the whiteboard's (`board.py`), when a whiteboard is on screen, and the
     documents' (`document.py`), when a structured document is; both, when
     both are side by side;
   - the workspace's (`workspace.py`): reading the files, and offering
     changes to them;
   - its own Python (`scratch.py`), when the tutor runs code;
   - the folders' (`mounts.py`): `/course`, `/activity`, `/activities`, and
     `/tutor` and `/memory` when it keeps notes;
3. what it may do to the student's work (`CHANGES`);
4. **how to teach**: the course's instructions, then the activity's (see
   below);
5. where the question is asked, when it is not somebody's work, and that
   staff are asking, when they are.

What is on screen decides only which kits a question gets. How the tutor
behaves (how it teaches, what it may change, whether it keeps notes or runs
code, which model answers) is set by the course and the activity, never by
the editor. A question with the same things open in the same activity gets
the same start every time, so a provider can serve it from its cache.

A tool call the model makes that it was not offered is refused, and never
reaches the browser (`_converse` in `tutor.py`).

## How a course sets its tutor up

**How it teaches is prose, in files.** Staff write it in the course's files
and the activity's, in the app like any other file, and the settings list
which files, in order (`instructions` in `/course/settings.json`, and in
`/activity/settings.json`, whose list replaces the course's). With no list,
it is `/course/TUTOR.md` then `/activity/TUTOR.md`. The tutor is told each
file there is, in the order listed, and follows the later where they differ
(`teaching` in `llms/tutor/briefing.py`). A path that isn't there yet is
skipped, and the settings editor notes it. When nothing from `/course/` is
told, `DEFAULT_TEACHING` comes first: hint first, point at what is off, do
not hand over the solution, be brief. Each file is cut at 20,000 characters
(`MOST_INSTRUCTIONS`), and the tutor is told so. The admin page previews
what the tutor is told, and how long it is (`POST
/admin/tutor/instructions/preview`), for the list in effect:
"Activity settings and files" and "Course settings and files" show it beside
the files, and ask again a couple of seconds after the files change.

Students may open both folders, so staff should write nothing in them they
would not have a student read.

**It answers the course's own people.** Whoever is enrolled in the course, in
any role, and platform admins (`answers` in `routes/tutor_settings.py`).
Somebody a guest link let in from outside the course, a guest or a visitor
signed in as themselves, has no tutor. The workspace's load says so up front
(`tutor: false`, from `describe_tutor` in `routes/workspace/endpoints.py`), and
their page draws no tutor panel: no chat, no "Edits on" switch, no thinking
control. Their layout is the one without the tutor (`layout_for`): `chat`
is `full`, and `file_and_chat` is `file`, the one file alone, with the files
taking the tutor's room. A question sent anyway is answered `NOT_A_MEMBER`
("The tutor answers the people in this course, so it can't answer you
here."), as a canned answer, with no model asked: a link handed around
spends nothing of the course's keys. (Were one answered, the briefing would
still teach by the default: it reads `TUTOR.md` only as the asker could, and
a guest cannot open either folder.) An activity whose tutor is switched off
(`tutor.answers` false) is not this: its panel is still drawn, and each
question there is answered that the tutor is unavailable.

**What it may do is a handful of switches** (`TutorConfig`,
`backend/database/models/course.py`), set for a course under `tutor` in
`/course/settings.json` and for an activity under `tutor` in
`/activity/settings.json` (see [FILESYSTEMS.md](FILESYSTEMS.md#settingsjson)). An
activity's setting holds over its course's, and a course's over the default.
"Not set" falls through (`routes/tutor_settings.py`):

| Setting | Default | What it decides |
| --- | --- | --- |
| Changes to the student's work | offer, or apply when allowed | `never`: it is not offered the tools that change the work, and says what to change instead. `offer`: each change is a card. `offer_or_apply`: a card, or made at once if the student turned on "Edits on" |
| The tutor keeps notes | on | off: no `/tutor` or `/memory`, so no notes, no progress files and no `run_file`; the Files menu leaves them out |
| The tutor runs code | on | off: no `run_python`. It never runs the student's own code either way |
| Model | the server's | which model answers. A student cannot name another (`?model=` is refused, 403); staff and platform admins may, to try one |
| Thinking levels offered | every level the model has | which levels the student's slider offers, of those the model has |
| Empty chat's title (`chat_title`) | "Ask the tutor" | what the chat says before the first question |
| Empty chat's description (`chat_description`) | "It can read your files in this activity." | the line under that title |
| Question box's hint (`chat_placeholder`) | "Ask a question…" | what the box a question is typed in says while it is empty |

`enabled` (whether the tutor answers at all) is the activity's
`tutor.answers`, stored as `tutor_enabled`.

The chat's three lines are words, not switches, and follow the same rule
one field at a time: an activity that sets only `chat_title` keeps the
course's description. Set to `""`, a line says nothing. The defaults read
right in every layout, the tutor alone with no file on screen included
(`CHAT_TITLE` and the rest in `database/models/course.py`).

**The layout limits what it may change.** An activity's `layout` says what
the student sees. In `file_and_chat`, one starter file beside the chat
(`layout_file`), the tutor is offered `propose_edit` for that file only, and
no `create_file`; a call for any other file is answered "not changed" by the
server, before the browser sees it (`workspace.only_edits`). In `chat`, the
chat alone, it is offered nothing that changes the work. A layout is about
a student's work only: asked in `/activity` or `/course`, the tutor is never
limited by one, and those files always open whole. The workspace's load
answers with what was resolved for whoever opened it (`tutor`, `model`,
`thinking_levels`, `tutor_changes`, `tutor_notes`, `chat_title`,
`chat_description`, `chat_placeholder`, `layout`, `layout_file`), and the
browser draws from that.

## What a question carries

A question says where the student is, not what is in their files
(`describe_screen` in `backend/llms/tutor/screen.py`). The browser sends it
as a `UserQuery` (`backend/llms/tutor/contract.py`): the question's text, the
snapshot it was asked at (`workspace_snapshot_id`), every file on screen
(`files_on_screen`: each panel of a split dock, each file once, as a
`ScreenFile` with its `EditorView`), the focused one (`focused_path`) and the
tabs behind (`background_tab_paths`). The question the model gets carries:
- the workspace's files, as of the snapshot the question was asked at: each
  one's path and size, and its first line when that says what it is, the
  way the tutor's folders are listed (at most 60; `list_files` lists the
  rest);
- every file on their screen, side by side included, the focused one first
  and marked "(focused)", each with a line:
  - its length in lines, or its type when it is not text ("a picture
    (image/png): read_file shows it to you");
  - for a starter file with a markdown file shown above it, that file's
    path: "(its metadata, shown above it: /activity/INSTRUCTIONS.md)"
    (`metadata_in_work` in `backend/routes/workspace/starter_files.py`);
  - what its editor shows of it: the lines in view, the cursor, a selection
    (`frontend/src/lib/workspace/editor-view.ts`);
  - for a file whose terminal shows runs, how many, and how the latest
    ended: "ran without error", or "raised" and its error line;
  - for a whiteboard, how many items of each kind are on it ("3 items: 2
    ink (handwriting: only the picture shows it), 1 steps",
    `board.brief`); for a structured document, its format, its size and the
    first lines of its description (`document.brief`). When more than one
    of its kind is on screen, the line names it for its read tool
    (`read_board with file_path "left.board"`);
- the files open in tabs behind those, by path;
- small whiteboards' items, or small documents' descriptions and JSON
  text, whole, exactly as `read_board` or `read_document` would answer, and
  the pictures of whiteboards with handwriting on them (see below);
- the listing of the tutor's other folders (`/course`, `/activity`, and
  `/tutor` and `/memory` when it keeps notes), as before (`mounts.listing`).

Everything else is fetched with a tool when the tutor needs it, and every
one of them answers as the student had it when they asked:

| What | Tool |
| --- | --- |
| a file's text, or an image file as the picture it is | `read_file` |
| what a run printed | `read_run_output` |
| a whiteboard's items, as JSON | `read_board` |
| a structured document's description in words, and its JSON text | `read_document` |
| the picture of the board, or of the document's editor, taken when they asked | `read_board` or `read_document` with `picture: true` |

The pictures are still taken when the student asks. The browser draws
each board and document editor on screen and stores the PNG as one of the
workspace's loose blobs, named by its sha256. The question names it by that
hash (`EditorView.picture_sha256`). The boards' items (`model_text`) and the
documents' text and description go with the question too, and the server
keeps them for `read_board` and `read_document` (`ScreenContents` in
`screen.py`): a large one reaches the model only as the line above. So the
student may go on working, or close the tab, while the tutor reads. A tool
result names a picture by its hash. The model is shown it only when the
workspace, or one of the tutor's folders, holds that blob (`pictures` in
`briefing.py`); so is a picture sent with the question. Runs are recorded
on their own; a file's `EditorView` names only the ids of the runs its
terminal shows (`execution_ids`). When the snapshot is refused, the code
files are left out of the question, and the boards and documents, which
carry what they hold, still go.

**One place decides what goes up front:** `build_up_front_context` in
`screen.py`, by one rule (`select_up_front`):
- the boards and documents on screen share one budget of 8,000 characters
  (`MOST_UP_FRONT`: about 3,000 tokens of JSON as Gemini counts it, 2,000
  of prose). The focused one is offered it first, then the rest in screen
  order: each whose items, or whose description and JSON text, as
  `read_board` or `read_document` answers with them, fit in what is left
  goes whole and takes that much of it;
- a whiteboard with handwriting on it (an item of kind `ink`) has its
  picture sent too, whatever its size: only the picture shows what was
  written, and a picture costs the same however much is drawn. At most two
  (`MOST_PICTURES_UP_FRONT`), the focused board's first;
- anything else is the line above, and every other picture waits for the
  tools.

Its line says what came with it ("Everything on it is below", "the picture
of the board taken when they asked is with this question"), and the board's
and the document's kits say not to read again what a question carries.
`read_board` and `read_document` are offered either way: for the picture,
and for what was too large to send. Why 8,000: reading costs a round,
and a round sends the whole prompt again. With gemini-3.8-flash, the round
that read a small board re-sent about 8,000 tokens, some 2,200 of them not
from the cache, for a few hundred tokens of items, and nearly every
question with a board or a document on screen read it. A larger one is cheaper
read on request: a 60-card deck (8,200 tokens) cost a question that read it
about the same in tokens not from the cache as sending it whole, and one
that did not need it half. A later model that guesses what an answer will
need, and sends it with the question, replaces `select_up_front`.

A 400-line file costs the lines the tutor reads, not 400, and a large board
or document costs what the tutor reads of it. A question about code reads
the file; one about a large board usually reads the board; one about how a
drawing without handwriting looks asks for the picture. The chip above the
chat box (`FilesOnScreen.svelte`) shows which files the tutor will be told
are on screen.

**Which file a tool means.** More than one board or document can be on
screen, side by side. Every tool that reads or changes a board or a
document takes an optional `file_path`, and both the server's reads and the browser's tools resolve it
by one rule (`resolve_file_path` in `screen.py`, `resolveFilePath` in
`frontend/src/lib/tutor/screen-files.ts`, word for word the same messages):
the named file if it is on screen; with none named, the only one of that
kind on screen, else the focused one if it is of that kind; otherwise the
call fails and names the ones it could mean. The browser finds the file
among the editors open by that path, not the panel in focus, so a change
card applies to the file the call named. A call from before `file_path`, in
a conversation's history, still reads as it did.

## Tutor tools

Every question is offered the workspace's reads below, and the tools of the
other kits it gets (see [One tutor](#one-tutor)). A question asked with a
whiteboard on screen also gets the board's tools (`board.py`): `read_board`
(the board as it was when they asked), `view_board` (as it is now, with a
fresh picture), `show_graph` and the changes. One asked with a structured
document on screen (a deck, a beat, a notebook, a molecule, a reading) gets
`read_document` (as it was when they asked), `view_document` (as it is now,
with a fresh picture) and `edit_document` (`document.py`,
`frontend/src/lib/documents/README.md`). A board beside a document gets
both. Each of those that reads or changes a board or a document takes
`file_path`, the file it means, when more than one of its kind is on screen
(see above). The tools that change the student's
work (`propose_edit`, `create_file`, `edit_document`, the board's changes)
are left out when the activity says `never`. The note tools are left out
when notes are off, `run_python` when the tutor does not run code, and
`run_file` (which runs a file of its own notes) when either is off.

| Tool | Runs | What it sees or does |
| --- | --- | --- |
| `list_files(path?)` | server | every file in the workspace and its folders, with its size; or one folder's, such as another activity's (`/activities/lab-2/work`) |
| `read_file(path, start_line?, end_line?, version?)` | server | a text file's lines, numbered; at most 400 lines a call, and it says where to read on. An image file (PNG, JPEG, GIF, WebP) comes back as the picture. With `version`, the file as it was at that version |
| `file_history(path, before_version?)` | server | a file's versions, newest first and numbered from 1 for the oldest: when, by whom, and its size; the newest 20, and `before_version` pages back |
| `search_files(pattern, regex?, ignore_case?, path_glob?)` | server | matching lines in every text file, as `path:line: text`; at most 50 |
| `find_definition(name)` | server | where a Python function or class of that name is defined, as `path:line: def ...`, in every Python file |
| `read_run_output(path?, runs?)` | server | what the latest runs printed (at most 5), whether they raised, and whether the file has changed since |
| `show_lines(path, start_line, end_line)` | browser | opens the file and highlights the lines on the student's screen |
| `propose_edit(path, find, replace, why)` | browser | a card with the change and Apply and Dismiss buttons; made at once if the student allows |
| `create_file(path, content, why)` | browser | a card with the new file and Create and Dismiss buttons; made at once if the student allows |
| `write_file(path, content)` | server | writes a file in `/tutor` or `/memory` |
| `edit_file(path, old_text, new_text)` | server | changes text that is in a `/tutor` or `/memory` file exactly once |
| `delete_file(path)` | server | deletes a file or folder from `/tutor` or `/memory` |
| `run_file(path)` | browser | runs a Python file from `/tutor` or `/memory` in a kernel of its own, with every folder at its own path; what it writes in `/tutor` and `/memory` is kept |
| `run_python(code)` | browser | runs a scratch snippet of the tutor's own in the student's browser, to check something or draw a figure |

The reads are in `backend/llms/tutor/workspace.py`. The browser tools are in
`frontend/src/lib/tutor/code.svelte.ts`. The card is
`ProposedChange.svelte`, and the workspace does the changing
(`codeHands`, in `frontend/src/lib/workspace/handles.ts`). The document's
and the board's changes are offered on a card too (`ProposedAction.svelte`,
`change` in `tools.ts`).

**The server reads what the student had when they asked.** A question carries
a snapshot of the workspace. The reads see the files at that snapshot,
including the asker's own unsaved drafts and never anyone else's. A question
without a snapshot, or with one taken by someone else, is read as the
workspace is now, and every answer says so. Each call first checks that the
asker may still read the workspace, by the rule the routes use
(`authorize_workspace_access`). Files over 1 MB are not read; the tool says to
search them instead.

**The student stays in charge of their files.** By default no tool changes
one. `propose_edit` and `create_file`, `edit_document` and the board's
changes answer "proposed" at once, and the change happens only when the
student presses Apply or Create. Where the activity allows it
(`offer_or_apply`, the default), a student can switch on "let the tutor
change my files without asking" in the chat's heading. The switch is kept in
their browser (`consent.svelte.ts`), and is not drawn where the activity says
`offer`. With it on, the same calls make the change at once and answer
"applied". The card says it was made without asking. The tutor is told not to
build on an offered change before it is applied (`CHANGES` in
`briefing.py`). What the student pressed, Apply or Dismiss, is kept against
the question (`wsfs_chat_choices`, `POST /wsfs/workspaces/{id}/chat/choices`)
and comes back with the transcript (`Turn.choices`), so after a reload each
card is drawn as it was left. A card pressed while its answer is still
arriving is kept too, and applied stays applied. The model is not told; it
sees an applied change in the files. An applied edit is one
step in the editor's undo history, so one Ctrl-Z takes it back. `find` must be
in the file exactly once, character for character; otherwise the tool refuses
and tells the model why. Apply checks again, so lines the student has changed
since are left alone. The model is told to look before it guesses, to point at
lines rather than paste them, to offer an edit only when asked or stuck, and
never to rewrite a whole file or solution (`SYSTEM` and `CHANGES_SYSTEM` in
`workspace.py`).

**Read-only.** A read-only workspace (`readonly_filesystem`), a file an add-on
keeps read-only, or an activity whose side panel owns the files: the browser
tools refuse to propose there, and Apply refuses too. The server also
refuses every write to a workspace the person may only read
([FILESYSTEMS.md](FILESYSTEMS.md)). A file an add-on keeps read-only, and a
side panel's files, are enforced in the browser only, as they are for the
student's own typing.

**The tutor's own folders.** Beside the workspace, a question may have:
- `/course` and `/activity`: the course's and the activity's files from
  staff;
- `/tutor` and `/memory`: the tutor's own files and notes about the
  **learner**, with its **progress files**. The learner is the person asking,
  except when course staff ask in a student's work: then these are the
  student's, read only, and the tutor is told it is answering staff
  (`filesystems.learner`, [FILESYSTEMS.md](FILESYSTEMS.md#the-tutors-folders));
- `/activities/<slug>/…`: the learner's other activities, opened only when
  asked for.

The reads read them by their whole path. The tutor writes only `/tutor` and
`/memory`. It keeps the student's progress in `/tutor/progress.md` and
`/memory/progress.md`, edited in place, so `file_history` shows how the
progress changed. It runs its Python files with every folder at its own path
(code mode). The student can read all of it. See
[FILESYSTEMS.md](FILESYSTEMS.md).

**Preparers and finishers.** A browser tool may have a server step on each
side (`preparers` in `tutor.py`). A preparer fills in the call before it
goes to the browser, and may return a `finish` that sees the browser's
result before the model does. `run_file` uses both:
- `FolderWriter.prepare_run` sends the folders' files;
- `finish_run` keeps what the run wrote in `/tutor` and `/memory`.

A finish that fails still lets the model hear what the browser said, with
the reason added.

**A tool that fails** on the server is told to the model as a failure, and the
answer goes on without it (`_carried_out` in `tutor.py`).

## Adding a tool

A tool belongs to a kit (`kit.py`): the paragraphs that say what it is for,
and the tools. Add it to the kit it belongs with, or make a kit and add it to
`briefing_for` in `briefing.py`. A tool that changes the student's work goes
in the kit's `CHANGE_TOOLS`, so `never` leaves it out. Say what the tool
does, not how to teach with it: that is the course's to say.

A server tool is a function from the call's input to `{"ok": ..., "text":
...}`, or a coroutine returning that; `briefing.py` binds it to the question.
A browser tool is listed in a module's `TOOLS` but has no server function: the
call goes to the browser in the answer stream, `lib/tutor/tools.ts` carries it
out, and `POST /chat/tools` returns the result. Nothing else is needed for
later questions: every answer's calls are recorded, and replayed to the model
with what each returned.

## What a later question carries

Earlier answers go back to the model as they happened: the words, then each
call, then its result (`_replayed` in `tutor.py`). Results are cut to 1,500
characters and pictures are left out. The ids are made fresh, because each
provider's own ids need not be valid for another.

Words alone are not enough. Kimi, shown its own earlier "Done -- retries is
now 5" with no call before it, said "Done" to every later edit and made
none. With the calls replayed it made them. GPT and Gemini made them either
way.

## Thinking levels

Each model's levels are in `OFFERED` (`llm.py`); the panel starts at the
least one offered. Kimi offers no `off`: with reasoning off it stops using
its tools, and answers "can you fix it?" with "I can't directly modify
files". Gemini offers no `off` because its API has none.

Tests: `backend/llms/tutor/__tests__/briefing.py` (the one tutor: settings,
kits by what is on screen and by the switches, a board beside a deck, the
course's and the activity's instructions, staff and guests), `screen.py`
(what a question carries, the rule for small boards and documents and the
shared budget, boards' handwriting, two boards side by side and
`resolve_file_path`, and `read_board`, `read_document` and an image's
`read_file`), `documents.py`,
`backend/routes/__tests__/tutor_settings.py`
(the routes: the load, `?model=`, the admin settings, who is answered and
the layout without the tutor, what the chat says),
`backend/llms/tutor/__tests__/workspace_tools.py` (the reads),
`folders.py` (the tutor's own folders), `tool_rounds.py` (the loop, against
every provider's fake, and a browser call the server prepares), `replayed.py`
(earlier answers, and how each provider is given them), `offers.py`, the
tests at the bottom of `code.svelte.ts` and `ProposedChange.svelte`, and,
with a real model, `e2e/browser/tutor-code.mjs`, `tutor-documents.mjs`,
`tutor-board.mjs` and `tutor-config.mjs` (`MODEL=<id>` picks the model).
