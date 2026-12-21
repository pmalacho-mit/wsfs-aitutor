"""The one tutor (`briefing.py`) and how its course sets it up
(`routes/tutor_settings.py`).

- settings: the activity's over the course's over the default, with a
  model's levels narrowed to those offered;
- the kits a question gets, by what is on screen and by the settings;
- how to teach: the course's TUTOR.md or the default, then the activity's
  TUTOR.md if it has one, then where it is asked and who asks.

A stand-in catalog of models (`_Catalog`) keeps model names and levels
the test's own. Every name and text here is made up for the test.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from conftest import TestSession
from database.models.course import Course, TutorConfig
from database.models.course_activity import CourseActivity, StarterFileSetting, WorkspaceConfig
from database.models.workspace import Workspace
from database.models.workspace_subscription import WorkspaceSubscription
from llms.tutor import board, briefing, document, mounts, scratch
from llms.tutor import tutor as tutoring
from llms.tutor import workspace as workspace_kit
from llms.tutor.__tests__.folders import _Here
from llms.tutor.contract import EditorView, ScreenFile, UserQuery
from routes import filesystems
from routes.__tests__.filesystems import someone, work_of
from routes.tutor_settings import TutorSettings, level_for, merge_configs, offered_levels, tutor_settings
from wsfs import main as wsfs
from wsfs.backend import get_backend


class _Catalog:
    """Two models: `plain`, the default, with every level, and `deep`, with
    only two."""

    model = "plain"
    offered_models = ("plain", "deep")

    def list_thinking_levels(self, model: str | None = None) -> tuple[str, ...]:
        return {"plain": ("off", "low", "medium", "high"), "deep": ("low", "high")}.get(model or self.model, ())

    def find_default_level(self, model: str | None = None) -> str | None:
        return {"plain": "medium", "deep": "high"}.get(model or self.model)


CATALOG = _Catalog()
READS = ["list_files", "read_file", "search_files", "find_definition", "file_history", "read_run_output", "show_lines"]


async def _set(session: TestSession, here: _Here, course: TutorConfig | None = None, activity: TutorConfig | None = None):
    """The course's and the activity's tutor settings, stored."""
    if course is not None:
        row = await session.get(Course, here.course.id)
        assert row is not None
        row.tutor_config = course
    if activity is not None:
        event = await session.get(CourseActivity, here.event.id)
        assert event is not None
        event.workspace_config = WorkspaceConfig(tutor=activity)
    await session.commit()


async def _settings(session: TestSession, workspace: Workspace) -> TutorSettings:
    return await tutor_settings(session, workspace, CATALOG)


async def _brief(session: TestSession, here: _Here, asker=None, workspace: Workspace | None = None, **query):
    """The briefing for one question, as the route builds it."""
    asker = asker or here.student
    workspace = workspace or here.work
    conversation = [
        tutoring.ChatMessage(role="system", text=tutoring.SYSTEM),
        tutoring.ChatMessage(role="user", text="Why does it crash?"),
    ]
    request = UserQuery(message_id=uuid4(), text="Why does it crash?", **query)
    settings = await _settings(session, workspace)
    return await briefing.brief_tutor(get_backend(), conversation, request, asker.id, workspace.id, settings)


def _board(path: str, summary: dict, picture: str | None = None) -> ScreenFile:
    return ScreenFile(
        entry=uuid4(), path=path, editor=EditorView(kind="board", model_text=json.dumps(summary), picture_sha256=picture)
    )


def _deck(path: str = "cells.cards", text: str = '{"cards": []}') -> ScreenFile:
    return ScreenFile(entry=uuid4(), path=path, editor=EditorView(kind="cards", model_text=text, description="Deck: Cells"))


def _systems(tutor_briefing: briefing.Briefing) -> list[str]:
    return [one.text for one in tutor_briefing.conversation if one.role == "system"]


def _names(tutor_briefing: briefing.Briefing) -> list[str]:
    return [tool.name for tool in tutor_briefing.tools]


def _call(tutor_briefing: briefing.Briefing, name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    """A server tool's result: the reads of what the question carried answer at once."""
    result = tutor_briefing.server[name](tool_input)
    assert isinstance(result, dict)
    return result


# -- settings ----------------------------------------------------------------------


def test_a_later_setting_holds_over_an_earlier_and_unset_falls_through():
    resolved_config = merge_configs(
        TutorConfig(changes="offer_or_apply", notes=True, runs_code=True),
        TutorConfig(changes="offer", thinking=["low"]),
        TutorConfig(notes=False),
        None,
    )
    assert (resolved_config.changes, resolved_config.notes, resolved_config.runs_code, resolved_config.thinking) == ("offer", False, True, ["low"])


def test_levels_offered_are_those_configured_that_the_model_has():
    assert offered_levels("deep", ["off", "high"], CATALOG) == ("high",)
    # None of them is one of its own: every level it has, rather than none.
    assert offered_levels("deep", ["off"], CATALOG) == ("low", "high")
    assert offered_levels("plain", [], CATALOG) == ("off", "low", "medium", "high")


def test_a_question_naming_no_level_gets_the_models_own_or_the_nearest_offered():
    def settings(*levels: str) -> TutorSettings:
        return TutorSettings(True, "offer", True, True, "plain", levels, None, None)

    assert level_for(settings("off", "low", "medium", "high"), "plain", None, CATALOG) == "medium"
    assert level_for(settings("off", "high"), "plain", None, CATALOG) == "high"
    assert level_for(settings("off", "low"), "plain", None, CATALOG) == "low"
    assert level_for(settings("off", "high"), "plain", "off", CATALOG) == "off"


async def test_unset_everywhere_is_the_default(test_session: TestSession):
    here = await _Here.create(test_session)
    settings = await _settings(test_session, here.work)
    assert (settings.enabled, settings.changes, settings.notes, settings.runs_code) == (True, "offer_or_apply", True, True)
    assert (settings.model, settings.thinking_levels) == ("plain", ("off", "low", "medium", "high"))
    assert (settings.course_id, settings.activity_id) == (here.course.id, here.event.id)


async def test_the_activitys_settings_hold_over_the_courses(test_session: TestSession):
    here = await _Here.create(test_session)
    await _set(
        test_session,
        here,
        course=TutorConfig(changes="offer", notes=False, model="deep", thinking=["off", "high"]),
        activity=TutorConfig(notes=True, runs_code=False),
    )
    settings = await _settings(test_session, here.work)
    assert (settings.changes, settings.notes, settings.runs_code) == ("offer", True, False)
    assert (settings.model, settings.thinking_levels) == ("deep", ("high",))

    # The course's files belong to no activity: the course's settings alone.
    course_files = await test_session.get(Workspace, here.course_files)
    assert course_files is not None
    in_course_files = await _settings(test_session, course_files)
    assert (in_course_files.notes, in_course_files.runs_code, in_course_files.activity_id) == (False, True, None)


async def test_a_model_the_server_no_longer_offers_is_the_servers_own(test_session: TestSession):
    here = await _Here.create(test_session)
    await _set(test_session, here, course=TutorConfig(model="retired"))
    assert (await _settings(test_session, here.work)).model == "plain"


# -- the kits ------------------------------------------------------------------------


async def test_by_default_a_question_has_every_kit_and_is_taught_hint_first(test_session: TestSession):
    here = await _Here.create(test_session)
    tutor_briefing = await _brief(test_session, here)

    assert _names(tutor_briefing) == [
        *(tool.name for tool in workspace_kit.TOOLS),
        "run_python",
        *(tool.name for tool in mounts.TOOLS),
    ]
    systems = _systems(tutor_briefing)
    # What every tutor is comes first, then the kits, what it may change, and
    # how to teach -- the narrower later.
    assert systems == [
        tutoring.SYSTEM,
        workspace_kit.kit(True).system,
        scratch.SYSTEM,
        mounts.kit(True, True).system,
        briefing.CHANGES["offer_or_apply"],
        briefing.DEFAULT_INSTRUCTIONS,
    ]
    assert set(tutor_briefing.server) <= set(_names(tutor_briefing))
    assert set(tutor_briefing.preparers) == {"run_file"}
    assert "/tutor" in tutor_briefing.conversation[-1].text


async def test_a_course_that_turns_things_off_takes_their_tools_away(test_session: TestSession):
    here = await _Here.create(test_session)
    await _set(test_session, here, course=TutorConfig(changes="never", notes=False, runs_code=False))
    tutor_briefing = await _brief(test_session, here)

    assert _names(tutor_briefing) == READS
    systems = _systems(tutor_briefing)
    assert briefing.CHANGES["never"] in systems
    assert not any(mounts.NOTES_SYSTEM in text or "propose_edit" in text for text in systems)
    assert set(tutor_briefing.server) <= set(READS) and tutor_briefing.preparers == {}
    # No notes: no /tutor or /memory among the folders.
    listing = tutor_briefing.conversation[-1].text
    assert "/course" in listing and "/tutor --" not in listing and "/memory --" not in listing


async def test_offer_only_keeps_the_change_tools_and_says_every_change_is_a_card(test_session: TestSession):
    here = await _Here.create(test_session)
    await _set(test_session, here, activity=TutorConfig(changes="offer"))
    tutor_briefing = await _brief(test_session, here)
    assert {"propose_edit", "create_file"} <= set(_names(tutor_briefing))
    assert briefing.CHANGES["offer"] in _systems(tutor_briefing)


async def test_the_layout_says_which_files_the_tutor_may_change(test_session: TestSession):
    """One file beside the chat: only that file, and no new one, even when
    the model asks for another. The chat alone: none."""
    here = await _Here.create(test_session)
    event = await test_session.get(CourseActivity, here.event.id)
    assert event is not None
    event.workspace_config = WorkspaceConfig(
        starter_files=[StarterFileSetting(path="/activity/main.py")], layout="file_and_chat", layout_file="/activity/main.py"
    )
    await test_session.commit()

    tutor_briefing = await _brief(test_session, here)
    assert "propose_edit" in _names(tutor_briefing) and "create_file" not in _names(tutor_briefing)
    assert any("it is the only file you may change" in text and "main.py" in text for text in _systems(tutor_briefing))
    edit = {"path": "main.py", "find": "a", "replace": "b", "why": "c"}
    assert await tutor_briefing.preparers["propose_edit"](edit) == {"input": edit}
    refusal = await tutor_briefing.preparers["propose_edit"]({**edit, "path": "other.py"})
    assert refusal["result"]["ok"] is False and "main.py" in refusal["result"]["text"]

    event = await test_session.get(CourseActivity, here.event.id)
    assert event is not None
    event.workspace_config = WorkspaceConfig(layout="chat")
    await test_session.commit()
    tutor_briefing = await _brief(test_session, here)
    assert not {"propose_edit", "create_file"} & set(_names(tutor_briefing))
    assert "propose_edit" not in tutor_briefing.preparers


async def test_the_layout_shapes_only_a_students_work(test_session: TestSession):
    """The activity's own files open whole under any layout: staff editing
    `/activity` of an activity set to `chat` still see their files, and the
    tutor there may still change them."""
    here = await _Here.create(test_session)
    event = await test_session.get(CourseActivity, here.event.id)
    assert event is not None
    event.workspace_config = WorkspaceConfig(layout="chat")
    await test_session.commit()
    activity_files = await test_session.get(
        Workspace, await filesystems.ensure_workspace(test_session, "activity", activity_id=here.event.id)
    )
    assert activity_files is not None

    assert (await _settings(test_session, here.work)).layout == "chat"
    shown_settings = await _settings(test_session, activity_files)
    assert shown_settings.layout == "full" and shown_settings.layout_file is None
    tutor_briefing = await _brief(test_session, here, asker=here.staff, workspace=activity_files)
    assert {"propose_edit", "create_file"} <= set(_names(tutor_briefing))


async def test_what_is_on_screen_brings_its_kit_first_and_the_settings_still_hold(test_session: TestSession):
    here = await _Here.create(test_session)
    summary = {"items": [{"id": "shape:a", "type": "math", "latex": "x^2 = 49"}]}
    on_board = await _brief(test_session, here, files_on_screen=[_board("sketch.tldr", summary, picture="b" * 64)])
    assert _names(on_board)[:7] == ["show_graph", "read_board", "view_board", *board.CHANGE_TOOLS]
    assert _systems(on_board)[1] == board.kit(True).system
    assert {"show_graph", "read_board"} <= set(on_board.server)
    # A small board goes whole (`screen.select_up_front`), its picture only on
    # request; read_board is offered all the same.
    question = on_board.conversation[-1]
    assert "- sketch.tldr, a whiteboard, 1 item: 1 math." in question.text
    assert '"latex":"x^2 = 49"' in question.text and question.images == ()
    read_result = _call(on_board, "read_board", {"picture": True})
    assert "x^2 = 49" in read_result["text"] and read_result["images"] == ["b" * 64]

    await _set(test_session, here, course=TutorConfig(changes="never"))
    empty_board = await _brief(test_session, here, files_on_screen=[_board("sketch.tldr", {"items": []})])
    assert _names(empty_board)[:4] == ["show_graph", "read_board", "view_board", "list_files"]
    with_document = await _brief(test_session, here, files_on_screen=[_deck()])
    assert _names(with_document)[:3] == ["read_document", "view_document", "list_files"]
    assert _systems(with_document)[1] == document.kit(False, {"cards"}).system
    assert "read_document" in with_document.server and "read_board" not in with_document.server
    question = with_document.conversation[-1]
    assert "- cells.cards, a structured document (cards), 13 characters of JSON -- Deck: Cells." in question.text
    assert '{"cards": []}' in question.text  # small, so whole

    # Text files bring no kit of their own.
    code = ScreenFile(entry=uuid4(), path="main.py", editor=EditorView(kind="code"))
    assert _names(await _brief(test_session, here, files_on_screen=[code]))[0] == "list_files"


async def test_a_board_beside_a_deck_brings_both_kits_and_both_are_listed(test_session: TestSession):
    here = await _Here.create(test_session)
    summary = {"items": [{"id": "shape:a", "type": "math", "latex": "x^2 = 49"}]}
    both = await _brief(
        test_session,
        here,
        files_on_screen=[_board("sketch.board", summary), _deck()],
        focused_path="sketch.board",
    )
    names = _names(both)
    assert names[:9] == [
        "show_graph",
        "read_board",
        "view_board",
        *board.CHANGE_TOOLS,
        "read_document",
        "view_document",
    ]
    assert "edit_document" in names
    assert _systems(both)[1:3] == [board.kit(True).system, document.kit(True, {"cards"}).system]
    assert {"show_graph", "read_board", "read_document"} <= set(both.server)
    question = both.conversation[-1].text
    assert "- sketch.board (focused), a whiteboard, 1 item: 1 math." in question
    assert "- cells.cards, a structured document (cards), 13 characters of JSON -- Deck: Cells." in question
    # One of each kind: no tool needs file_path, so the lines name none.
    assert "file_path" not in question
    assert "x^2 = 49" in _call(both, "read_board", {})["text"]
    assert "`cells.cards` (cards)" in _call(both, "read_document", {})["text"]

    # Two boards: each line names its board for read_board, and a read that
    # names none, with neither focused, is refused, naming both.
    two = await _brief(test_session, here, files_on_screen=[_board("a.board", summary), _board("b.board", summary)])
    assert 'read_board with file_path "a.board"' in two.conversation[-1].text
    assert 'read_board with file_path "b.board"' in two.conversation[-1].text
    refusal = _call(two, "read_board", {})
    assert refusal["ok"] is False and "a.board, b.board" in refusal["text"]
    for tool in two.tools:
        if tool.name in ("read_board", "view_board", *board.CHANGE_TOOLS):
            assert "file_path" in tool.input_schema["properties"], tool.name


async def test_no_kit_says_how_to_teach_or_what_the_subject_is():
    for kit in (board.kit(True), document.kit(True), workspace_kit.kit(True), scratch.KIT, mounts.kit(True, True)):
        assert "calculus" not in kit.system and "answer key" not in kit.system
        assert "Be a tutor" not in kit.system and "Keep chat replies short" not in kit.system
    assert "coding workspace" not in tutoring.SYSTEM and "Be direct" not in tutoring.SYSTEM


# -- how to teach ------------------------------------------------------------------


async def test_the_courses_then_the_activitys_instructions_are_said_last(test_session: TestSession):
    here = await _Here.create(test_session)
    await wsfs.place(
        workspace=here.course_files, files={"TUTOR.md": "Answer in haiku.\n"}, user=here.staff.id, warm=False
    )

    # No /activity/TUTOR.md: nothing from the activity.
    systems = _systems(await _brief(test_session, here))
    assert briefing.DEFAULT_INSTRUCTIONS not in systems
    assert systems[-1].startswith("THE COURSE'S INSTRUCTIONS") and "Answer in haiku." in systems[-1]
    assert not any(text.startswith("THIS ACTIVITY'S INSTRUCTIONS") for text in systems)

    # The activity's own TUTOR.md, once there is one, after the course's.
    activity_files = await filesystems.ensure_workspace(test_session, "activity", activity_id=here.event.id)
    await wsfs.place(
        workspace=activity_files, files={"TUTOR.md": "Ask about loops first.\n"}, user=here.staff.id, warm=False
    )
    systems = _systems(await _brief(test_session, here))
    course_text, activity_text = systems[-2:]
    assert course_text.startswith("THE COURSE'S INSTRUCTIONS") and "Answer in haiku." in course_text
    assert activity_text.startswith("THIS ACTIVITY'S INSTRUCTIONS, from its staff (/activity/TUTOR.md)")
    assert "Ask about loops first." in activity_text


async def test_the_instructions_are_the_files_the_settings_list_in_order(test_session: TestSession):
    """The course's list, or the activity's over it: each file there that
    says anything, in the order listed; one that isn't there is skipped."""
    here = await _Here.create(test_session)
    await wsfs.place(
        workspace=here.course_files,
        files={"TUTOR.md": "Course tutor.\n", "STYLE.md": "Course style.\n"},
        user=here.staff.id,
        warm=False,
    )
    activity_files = await filesystems.ensure_workspace(test_session, "activity", activity_id=here.event.id)
    await wsfs.place(workspace=activity_files, files={"DETAILS.md": "Week details.\n"}, user=here.staff.id, warm=False)

    paths = ["/course/STYLE.md", "/activity/DETAILS.md", "/course/MISSING.md", "/course/TUTOR.md"]
    await _set(test_session, here, course=TutorConfig(instructions=paths))
    systems = _systems(await _brief(test_session, here))
    texts = [text for text in systems if "INSTRUCTIONS, from its staff" in text]
    assert [text.split("(")[1].split(")")[0] for text in texts] == [
        "/course/STYLE.md",
        "/activity/DETAILS.md",
        "/course/TUTOR.md",
    ]
    assert "follow them" in texts[0] and all("Where they differ" in text for text in texts[1:])
    assert briefing.DEFAULT_INSTRUCTIONS not in systems

    # The activity's list holds over the course's; with nothing from the
    # course's files in it, the default says how to teach, first.
    await _set(test_session, here, activity=TutorConfig(instructions=["/activity/DETAILS.md"]))
    systems = _systems(await _brief(test_session, here))
    texts = [text for text in systems if "INSTRUCTIONS, from its staff" in text]
    assert len(texts) == 1 and "Week details." in texts[0]
    assert systems.index(briefing.DEFAULT_INSTRUCTIONS) < systems.index(texts[0])


async def test_someone_who_may_not_open_the_courses_files_is_not_taught_by_them(test_session: TestSession):
    """A guest -- in the work by a guest link, enrolled nowhere -- is taught
    by the default: not the course's or the activity's TUTOR.md, which they
    may not open."""
    here = await _Here.create(test_session)
    await wsfs.place(
        workspace=here.course_files, files={"TUTOR.md": "Made-up course rule.\n"}, user=here.staff.id, warm=False
    )
    activity_files = await filesystems.ensure_workspace(test_session, "activity", activity_id=here.event.id)
    await wsfs.place(
        workspace=activity_files, files={"TUTOR.md": "Made-up activity rule.\n"}, user=here.staff.id, warm=False
    )
    guest, _ = await someone(test_session)
    await WorkspaceSubscription(user_id=guest.id, workspace_id=here.work.id).create(test_session)

    systems = _systems(await _brief(test_session, here, asker=guest))
    assert systems[-1] == briefing.DEFAULT_INSTRUCTIONS
    assert not any("Made-up" in text for text in systems)


async def test_a_long_tutor_md_is_cut_and_says_so(test_session: TestSession):
    here = await _Here.create(test_session)
    await wsfs.place(
        workspace=here.course_files,
        files={"TUTOR.md": "x" * (briefing.MOST_INSTRUCTIONS + 500)},
        user=here.staff.id,
        warm=False,
    )
    [course_text] = [text for text in _systems(await _brief(test_session, here)) if "COURSE'S INSTRUCTIONS" in text]
    assert "x" * briefing.MOST_INSTRUCTIONS in course_text and "x" * (briefing.MOST_INSTRUCTIONS + 1) not in course_text
    assert "(cut" in course_text


async def test_staff_are_answered_as_staff_except_in_their_own_work(test_session: TestSession):
    here = await _Here.create(test_session)
    assert briefing.STAFF_NOTICE not in _systems(await _brief(test_session, here))

    # About a student's work, and in the course's own files: as staff.
    await mounts_subscribed(test_session, here)
    assert _systems(await _brief(test_session, here, asker=here.staff))[-1] == briefing.STAFF_NOTICE
    course_files = await test_session.get(Workspace, here.course_files)
    in_files = _systems(await _brief(test_session, here, asker=here.staff, workspace=course_files))
    assert in_files[-2] == f"WHERE THIS QUESTION IS ASKED: {filesystems.ABOUT['course']}"
    assert in_files[-1] == briefing.STAFF_NOTICE

    # In their own work they are trying the tutor out, as a student would.
    own = await work_of(test_session, here.staff, here.event)
    assert briefing.STAFF_NOTICE not in _systems(await _brief(test_session, here, asker=here.staff, workspace=own))


async def mounts_subscribed(session: TestSession, here: _Here) -> None:
    """Staff in the student's work, as they are once they open it."""
    from database.models.workspace_subscription import WorkspaceSubscription

    await WorkspaceSubscription(user_id=here.staff.id, workspace_id=here.work.id).create(session)
