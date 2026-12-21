"""The tutor looking around a workspace: the read tools in `workspace.py`.

Files are made the way a client makes them, through the transactions route;
each test then reads them as a question's tools would, through a `TutorView`
bound to that question -- its workspace, its snapshot, the person asking --
and the routes' own rule for who may read a workspace.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest

from conftest import (
    TestClient,
    TestCourse,
    TestSession,
    TestStudent,
    TestStudentHeader,
    TestWorkspace,
)
from database.models.course_enrollment import CourseEnrollment
from database.models.user import User
from database.models.workspace_subscription import WorkspaceSubscription
from database.sqlmodel_utils.management import create_tables_for_models
from llms.providers.base import ToolCall
from llms.tutor import mounts, scratch
from llms.tutor import workspace as workspace_kit
from llms.tutor import models as tutor_models
from routes.__tests__.filesystems import tables as filesystem_tables
from routes.dependencies import authorize_workspace_access
from wsfs import models as wsfs
from wsfs.backend import get_backend
from wsfs.minted import mint


class _Client:
    """One student's view of one workspace, through the transaction route."""

    def __init__(self, client: TestClient, header: tuple[str, str], workspace: UUID):
        self.client = client
        self.header = header
        self.workspace = workspace
        self.at = f"/wsfs/workspaces/{workspace}"
        self.versions: dict[UUID, dict[str, str]] = {}
        """Each entry's versions as this client last knew them: what a snapshot names."""

    async def submit(self, **request: object) -> tuple[UUID, dict[str, Any]]:
        transaction = mint()
        body = {"transaction": str(transaction), **request}
        response = await self.client.post(f"{self.at}/transactions", json=body, headers=[self.header])
        return transaction, response.json()

    async def folder(self, name: str) -> UUID:
        entry = mint()
        _, answer = await self.submit(op="create", id=str(entry), type="folder", name=name, content=None)
        assert answer["rejected"] is False, answer
        return entry

    async def create(self, name: str, text: str, parent: UUID | None = None) -> UUID:
        entry = mint()
        version, answer = await self.submit(
            op="create",
            id=str(entry),
            type="file",
            name=name,
            parent=None if parent is None else str(parent),
            content={"type": "text", "content": text},
        )
        assert answer["rejected"] is False, answer
        self.versions[entry] = {
            key: str(version) for key in ("name_version", "parent_version", "deleted_version", "content_version")
        }
        return entry

    async def write(self, entry: UUID, text: str, **more: object) -> UUID:
        version, answer = await self.submit(
            op="write",
            id=str(entry),
            content_version=self.versions[entry]["content_version"],
            content={"type": "text", "content": text},
            **more,
        )
        assert answer["rejected"] is False, answer
        self.versions[entry]["content_version"] = str(version)
        return version

    async def snapshot(self) -> UUID:
        """Every file this client made, at the versions it last knew."""
        snapshot_id, answer = await self.submit(
            op="snapshot",
            id=str(next(iter(self.versions))),
            entries=[{"id": str(entry), **versions} for entry, versions in self.versions.items()],
        )
        assert answer["rejected"] is False, answer
        return snapshot_id

    async def record_run(self, entry: UUID, snapshot: UUID, outputs: list[Any], ok: bool) -> None:
        _, answer = await self.submit(
            op="execute", id=str(entry), snapshot=str(snapshot), outputs=outputs, ok=ok
        )
        assert answer["rejected"] is False, answer


async def _student(
    session: TestSession, client: TestClient, student: TestStudent, header: tuple[str, str], workspace: TestWorkspace
) -> _Client:
    await create_tables_for_models(session, WorkspaceSubscription, *wsfs.TABLES, *tutor_models.TABLES)
    await filesystem_tables(session)  # a question looks for the course's folders (`mounts.py`)
    await WorkspaceSubscription(user_id=student.id, workspace_id=workspace.id).create(session)
    return _Client(client, header, workspace.id)


def _make_view(workspace: TestWorkspace, user: UUID, snapshot: UUID | None) -> workspace_kit.TutorView:
    """A question's view, as `briefing.brief_tutor` builds one."""
    return workspace_kit.TutorView(
        backend=get_backend(),
        workspace_id=workspace.id,
        user_id=user,
        workspace_snapshot_id=snapshot,
        authorize=authorize_workspace_access,
    )


BUGGY = "def average(xs):\n    return sum(xs) / len(xs)\n\nprint(average([]))\n"


# -- what the tools read ------------------------------------------------------------


async def test_the_files_are_listed_as_the_student_had_them_when_they_asked(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("main.py", BUGGY)
    src = await me.folder("src")
    await me.create("util.py", "X = 1\n", parent=src)
    snapshot = await me.snapshot()
    await me.create("later.py", "made after the question\n")

    listing = await _make_view(test_workspace, test_student.id, snapshot).list_files({})

    assert listing["ok"], listing
    assert "as it was when the student asked: 2 files" in listing["text"]
    assert f"main.py  ({len(BUGGY.encode())} bytes)" in listing["text"]
    assert "src/util.py  (6 bytes)" in listing["text"]
    assert "later.py" not in listing["text"]


async def test_a_file_is_read_as_it_was_when_the_question_was_asked_with_its_lines_numbered(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", "print('first')\n")
    await me.write(main, BUGGY)
    snapshot = await me.snapshot()
    await me.write(main, "print('typed after asking')\n")

    read_result = await _make_view(test_workspace, test_student.id, snapshot).read_file({"path": "./main.py"})

    assert read_result["ok"], read_result
    assert read_result["text"].splitlines() == [
        "main.py, lines 1-4 of 4, as it was when the student asked:",
        "1\tdef average(xs):",
        "2\t    return sum(xs) / len(xs)",
        "3\t",
        "4\tprint(average([]))",
    ]


async def test_a_draft_in_the_asker_s_own_snapshot_is_what_is_read(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    """Typing that reached nobody is still what was on their screen."""
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", "saved\n")
    await me.write(main, "typed, kept as a draft\n", draft=True)
    snapshot = await me.snapshot()

    read_result = await _make_view(test_workspace, test_student.id, snapshot).read_file({"path": "main.py"})

    assert "1\ttyped, kept as a draft" in read_result["text"], read_result


async def test_another_person_s_snapshot_is_not_read_and_neither_are_their_drafts(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
    test_course: TestCourse,
):
    """A question naming somebody else's snapshot reads the workspace as it is
    now -- accepted versions only -- and says so."""
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", "saved\n")
    await me.write(main, "my unsent typing\n", draft=True)
    mine = await me.snapshot()
    colleague = await User(email=f"colleague-{uuid4()}@example.edu").create(test_session)
    await CourseEnrollment(user_id=colleague.id, course_id=test_course.id, role="assistant").create(test_session)
    await WorkspaceSubscription(user_id=colleague.id, workspace_id=test_workspace.id).create(test_session)

    read_result = await _make_view(test_workspace, colleague.id, mine).read_file({"path": "main.py"})

    assert "my unsent typing" not in read_result["text"]
    assert "1\tsaved" in read_result["text"]
    assert "as it is now (the snapshot this question was asked at could not be found)" in read_result["text"]


async def test_without_a_snapshot_the_workspace_is_read_as_it_is_now_and_says_so(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    src = await me.folder("src")
    await me.create("util.py", "X = 1\n", parent=src)

    listing = await _make_view(test_workspace, test_student.id, None).list_files({})

    assert "as it is now (this question was asked without a snapshot of the files)" in listing["text"]
    assert "src/util.py" in listing["text"]


async def test_a_path_with_no_file_is_refused_with_the_files_there_are(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    src = await me.folder("src")
    await me.create("util.py", "X = 1\n", parent=src)
    await me.create("main.py", BUGGY)
    view = _make_view(test_workspace, test_student.id, await me.snapshot())

    missing = await view.read_file({"path": "mian.py"})
    assert missing["ok"] is False
    assert "There is no file mian.py" in missing["text"]
    assert "main.py, src/util.py" in missing["text"]

    folder = await view.read_file({"path": "src"})
    assert folder["ok"] is False and "src is a folder" in folder["text"]

    # The end of a path names the one file it ends.
    result = await view.read_file({"path": "util.py"})
    assert result["ok"] and result["text"].startswith("src/util.py, lines 1-1 of 1")


async def test_a_file_too_large_to_read_is_refused_and_search_is_suggested(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(workspace_kit, "MOST_BYTES_READ", 100)
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("data.csv", "a,b\n" * 50)
    view = _make_view(test_workspace, test_student.id, await me.snapshot())

    read_result = await view.read_file({"path": "data.csv"})
    assert read_result["ok"] is False
    assert "too large to read (200 bytes)" in read_result["text"] and "search_files" in read_result["text"]

    search_result = await view.search_files({"pattern": "a,b"})
    assert "Not searched, too large: data.csv." in search_result["text"]


async def test_a_long_file_is_read_a_part_at_a_time_and_says_where_to_read_on(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(workspace_kit, "MOST_LINES_SHOWN", 3)
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("long.py", "".join(f"line_{n} = {n}\n" for n in range(1, 11)))
    view = _make_view(test_workspace, test_student.id, await me.snapshot())

    first = await view.read_file({"path": "long.py"})
    assert first["text"].splitlines()[0] == "long.py, lines 1-3 of 10, as it was when the student asked:"
    assert "Read on with start_line=4" in first["text"]

    later = await view.read_file({"path": "long.py", "start_line": 9, "end_line": 20})
    assert later["text"].splitlines()[1:] == [" 9\tline_9 = 9", "10\tline_10 = 10"]

    past = await view.read_file({"path": "long.py", "start_line": 11})
    assert past["ok"] is False and "has only 10 lines" in past["text"]


async def test_search_finds_lines_by_text_or_by_pattern_in_the_files_a_glob_names(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("main.py", BUGGY)
    src = await me.folder("src")
    await me.create("stats.py", "def average(xs):\n    return 0\n", parent=src)
    await me.create("notes.md", "average is broken\n")
    view = _make_view(test_workspace, test_student.id, await me.snapshot())

    plain = await view.search_files({"pattern": "average(", "path_glob": "*.py"})
    assert plain["text"].splitlines()[1:] == [
        "main.py:1: def average(xs):",
        "main.py:4: print(average([]))",
        "src/stats.py:1: def average(xs):",
    ]

    # A glob with no folder in it is matched against each file's name too.
    by_glob = await view.search_files({"pattern": "def", "path_glob": "stats.*"})
    assert by_glob["text"].splitlines()[1:] == ["src/stats.py:1: def average(xs):"]

    pattern = await view.search_files({"pattern": r"len\(\w+\)", "regex": True})
    assert pattern["text"].splitlines()[1:] == ["main.py:2:     return sum(xs) / len(xs)"]

    nothing = await view.search_files({"pattern": "AVERAGE IS"})
    assert nothing["ok"] and nothing["text"].startswith("Nothing matches")
    by_case = await view.search_files({"pattern": "AVERAGE IS", "ignore_case": True})
    assert by_case["text"].splitlines()[1:] == ["notes.md:1: average is broken"]

    bad_regex = await view.search_files({"pattern": "(", "regex": True})
    assert bad_regex["ok"] is False and "regular expression" in bad_regex["text"]


async def test_a_definition_is_found_by_name_in_every_python_file_and_nowhere_else(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("main.py", BUGGY)
    src = await me.folder("src")
    await me.create("stats.py", "class Stats:\n    async def average(self, xs):\n        return 0\n", parent=src)
    await me.create("notes.md", "def average(xs): is in main.py\n")
    view = _make_view(test_workspace, test_student.id, await me.snapshot())

    found = await view.find_definition({"name": "average"})
    assert found["text"].splitlines()[1:] == [
        "main.py:1: def average(xs):",
        "src/stats.py:2: async def average(self, xs):",
    ]
    assert found["data"] == {"definitions": 2}

    # A call is not a definition, and a longer name is another name.
    assert (await view.find_definition({"name": "Stats"}))["text"].splitlines()[1:] == ["src/stats.py:1: class Stats:"]
    assert (await view.find_definition({"name": "avg"}))["text"].startswith("No Python file defines avg")

    not_a_name = await view.find_definition({"name": "average("})
    assert not_a_name["ok"] is False and "not a Python name" in not_a_name["text"]


async def test_the_latest_runs_are_read_with_what_they_printed_and_whether_the_code_has_changed_since(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", "print('hi')\n")
    before = await me.snapshot()
    await me.record_run(main, before, [{"output_type": "stream", "name": "stdout", "text": "hi\n"}], ok=True)
    await me.write(main, BUGGY)
    snapshot = await me.snapshot()
    crash = {
        "output_type": "error",
        "ename": "ZeroDivisionError",
        "evalue": "division by zero",
        "traceback": ["Traceback (most recent call last):", '  File "main.py", line 2', "\x1b[31mZeroDivisionError\x1b[0m: division by zero"],
    }
    await me.record_run(main, snapshot, [crash], ok=False)
    view = _make_view(test_workspace, test_student.id, snapshot)

    latest = await view.read_run_output({"path": "main.py"})
    assert latest["ok"], latest
    assert "Run 1: main.py" in latest["text"] and "it raised an error." in latest["text"]
    assert "ZeroDivisionError: division by zero" in latest["text"]
    assert "\x1b[" not in latest["text"]
    assert "different version" not in latest["text"]

    both = await view.read_run_output({"runs": 2})
    assert "Run 2: main.py" in both["text"] and "it ran without error." in both["text"]
    assert "It ran a different version of main.py than the one the student asked about." in both["text"]
    assert "```\nhi\n```" in both["text"]


async def test_a_file_never_run_has_no_runs_to_read(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("main.py", BUGGY)
    read_result = await _make_view(test_workspace, test_student.id, await me.snapshot()).read_run_output({"path": "main.py"})
    assert read_result["ok"] and read_result["text"] == "No runs of main.py have been recorded."


# -- who may read ---------------------------------------------------------------------


async def test_a_person_who_may_not_read_the_workspace_reads_nothing_through_any_tool(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    """The routes' own rule, asked before every read: a question outlives the
    request that asked it, and access can be taken away in between."""
    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    await me.create("main.py", BUGGY)
    snapshot = await me.snapshot()
    stranger = await User(email=f"stranger-{uuid4()}@example.edu").create(test_session)

    for view in (_make_view(test_workspace, stranger.id, snapshot), _make_view(test_workspace, stranger.id, None)):
        for tool, tool_input in (
            (view.list_files, {}),
            (view.read_file, {"path": "main.py"}),
            (view.search_files, {"pattern": "average"}),
            (view.read_run_output, {}),
        ):
            answer = await tool(tool_input)
            assert answer == {"ok": False, "text": workspace_kit.NO_ACCESS, "images": [], "data": None}, tool


# -- every question may look --------------------------------------------------------


class _Reads:
    """A tutor that reads main.py when it may use tools, then answers in words.
    Keeps what it was offered and given each round."""

    model = "a-model"
    offered_models = ("a-model",)
    configured = True

    def __init__(self) -> None:
        self.rounds: list[tuple[list[str], list[Any]]] = []

    def list_thinking_levels(self, model: str | None = None) -> tuple[str, ...]:
        return ()

    def find_default_level(self, model: str | None = None) -> None:
        return None

    def messages(self, conversation: Any) -> list[Any]:
        return [{"role": one.role, "content": one.text} for one in conversation]

    async def converse(self, messages: list[Any], tools: Any, model: Any, thinking_level: Any, tool_choice: str = "auto"):
        self.rounds.append(([tool.name for tool in tools], list(messages)))
        if len(self.rounds) == 1:
            yield ToolCall(id="c1", name="read_file", input={"path": "main.py"})
        else:
            yield "It divides by zero when the list is empty."


async def test_a_plain_question_is_offered_the_workspace_tools_and_reads_the_snapshot_it_was_asked_at(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    """No board, no document: a question about code. Its tutor is told what
    the tools are for, offered them, and its read goes through the route's
    own `TutorView` -- this question's snapshot, this student."""
    from llms.tutor.__tests__.routes import _answer_with

    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", BUGGY)
    snapshot = await me.snapshot()
    await me.write(main, "print('changed after asking')\n")
    tutor = _Reads()

    with _answer_with(tutor):
        token = (
            await test_client.post(
                f"{me.at}/chat",
                headers=[test_student_header],
                json={"message_id": str(uuid4()), "text": "Why does my program crash?", "workspace_snapshot_id": str(snapshot)},
            )
        ).json()["token"]
        stream_response = await test_client.get(f"{me.at}/chat/stream", params={"token": token}, headers=[test_student_header])

    assert "It divides by zero" in stream_response.text
    tools, first = tutor.rounds[0]
    # The one tutor's kits, by the defaults: the workspace's, its own Python,
    # and the folders' (`briefing.py`).
    assert tools == [tool.name for tool in [*workspace_kit.TOOLS, scratch.RUN_PYTHON, *mounts.TOOLS]]
    assert {"role": "system", "content": workspace_kit.kit(True).system} in first
    _, second = tutor.rounds[1]
    result = second[-1]
    assert result["role"] == "tool" and result["tool_call_id"] == "c1"
    assert "2\t    return sum(xs) / len(xs)" in result["content"][0]["text"]
    assert "changed after asking" not in result["content"][0]["text"]


async def test_every_file_on_screen_is_recorded_with_the_question_boards_and_documents_included(
    test_session: TestSession,
    test_client: TestClient,
    test_student: TestStudent,
    test_student_header: TestStudentHeader,
    test_workspace: TestWorkspace,
):
    """A `ChatAttachment` row per file on screen and run its terminal showed,
    or one with no run: a board and a document as much as a text file, and a
    file shown in two panels once. The transcript reads them back by file."""
    import json

    from sqlmodel import col, select

    from llms.tutor.__tests__.routes import _answer_with

    me = await _student(test_session, test_client, test_student, test_student_header, test_workspace)
    main = await me.create("main.py", BUGGY)
    sketch = await me.create("sketch.board", "{}")
    deck = await me.create("cells.cards", '{"cards": []}')
    snapshot = await me.snapshot()
    run, answer = await me.submit(op="execute", id=str(main), snapshot=str(snapshot), outputs=[], ok=True)
    assert answer["rejected"] is False, answer

    message_id = uuid4()
    files_on_screen = [
        {"entry": str(main), "path": "main.py", "editor": {"kind": "code", "execution_ids": [str(run)]}},
        {
            "entry": str(sketch),
            "path": "sketch.board",
            "editor": {"kind": "board", "model_text": json.dumps({"items": []}), "execution_ids": [str(run)]},
        },
        {"entry": str(deck), "path": "cells.cards", "editor": {"kind": "cards", "model_text": '{"cards": []}'}},
        {"entry": str(main), "path": "main.py", "editor": {"kind": "code"}},
    ]
    with _answer_with(_Reads()):
        token = (
            await test_client.post(
                f"{me.at}/chat",
                headers=[test_student_header],
                json={
                    "message_id": str(message_id),
                    "text": "What is on my screen?",
                    "workspace_snapshot_id": str(snapshot),
                    "files_on_screen": files_on_screen,
                    "focused_path": "sketch.board",
                },
            )
        ).json()["token"]
        await test_client.get(f"{me.at}/chat/stream", params={"token": token}, headers=[test_student_header])

    rows = (
        await test_session.exec(
            select(tutor_models.ChatAttachment).where(col(tutor_models.ChatAttachment.message_id) == message_id)
        )
    ).all()
    assert sorted((str(row.entry_id), str(row.execution_id)) for row in rows) == sorted(
        [(str(main), str(run)), (str(sketch), str(run)), (str(deck), "None")]
    )

    [turn] = (await test_client.get(f"{me.at}/chat", headers=[test_student_header])).json()["turns"]
    assert turn["message_id"] == str(message_id) and turn["workspace_snapshot_id"] == str(snapshot)
    recorded_runs = {file["entry"]: [run["transaction"] for run in file["executions"]] for file in turn["files_on_screen"]}
    assert recorded_runs == {str(main): [str(run)], str(sketch): [str(run)], str(deck): []}
