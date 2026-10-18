"""MP-52 (wave 5): the buttons under the card - the composition and the callback length, the wait for a file (success, cancel, timeout, wrong
type), the repeat with repeat_of, the busy slot, the plan of a run with a file. Offline: the Telegram objects are plain fakes."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.bot.handlers import documents as docs_handler
from app.bot.handlers import research as research_handler
from app.bot.handlers.base import cmd_cancel
from app.bot.keyboards import REPEAT_COMPARE_PREFIX, REPEAT_UPLOAD_PREFIX, UPLOAD_CANCEL, get_card_keyboard
from app.config import Settings
from app.domain.models import ResearchRequest
from app.domain.upload_wait import ALLOWED_EXT, UploadWait, allowed_type, upload_wait
from app.services.runner import ResearchRunner

RUN = "ab12cd34"


def _run(coro):
    """A private loop: asyncio.run would reset the thread's current loop for the tests that come after this file."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _buttons(kb):
    return [b for row in kb.inline_keyboard for b in row]


# ---- the keyboard ------------------------------------------------------------------------------------------------------------------------------------------


def test_the_card_keyboard_has_the_two_repeats_then_the_deepening_buttons_without_duplicates():
    kb = get_card_keyboard(RUN, ["LSN", "checkpoints"])
    buttons = _buttons(kb)
    assert [b.callback_data for b in buttons] == [
        f"{REPEAT_UPLOAD_PREFIX}{RUN}", f"{REPEAT_COMPARE_PREFIX}{RUN}", f"dp:{RUN}:0", f"dp:{RUN}:1"]
    assert buttons[0].text == "📎 Добавить документ и повторить" and buttons[1].text == "🔁 Повторить и сравнить"
    assert len({b.callback_data for b in buttons}) == len(buttons)


def test_every_callback_of_the_card_is_at_most_64_bytes():
    kb = get_card_keyboard(RUN, ["a" * 80, "b", "c", "d", "e", "f"])  # four aspects at most
    for b in _buttons(kb):
        assert len(b.callback_data.encode()) <= 64
    assert len(_buttons(kb)) == 2 + 4


def test_without_a_run_id_there_is_no_card_keyboard_and_without_aspects_only_the_repeats():
    assert get_card_keyboard("", ["x"]) is None
    assert [b.callback_data for b in _buttons(get_card_keyboard(RUN, []))] == [f"{REPEAT_UPLOAD_PREFIX}{RUN}", f"{REPEAT_COMPARE_PREFIX}{RUN}"]
    assert UPLOAD_CANCEL == "rx" and len(UPLOAD_CANCEL) <= 64


# ---- the wait for a file -----------------------------------------------------------------------------------------------------------------------------------


def test_the_wait_is_taken_by_the_file_inside_the_time_and_is_gone_after_it():
    w = UploadWait(ttl_s=600)
    w.arm(7, RUN, chat_id=1, prompt_message_id=2, now=1000.0)
    assert w.has(7, now=1500.0)
    entry = w.take(7, now=1500.0)
    assert entry is not None and entry.run_id == RUN and entry.prompt_message_id == 2
    assert w.take(7, now=1501.0) is None  # taken once


def test_the_wait_times_out_after_ten_minutes():
    w = UploadWait(ttl_s=600)
    w.arm(7, RUN, chat_id=1, prompt_message_id=2, now=1000.0)
    assert w.has(7, now=1599.0) is True
    assert w.has(7, now=1600.0) is False  # ten minutes from the arming
    assert w.take(7, now=1700.0) is None


def test_the_wait_is_cancelled_by_the_button_or_the_command():
    w = UploadWait()
    w.arm(7, RUN, chat_id=1, prompt_message_id=2)
    assert w.cancel(7) is True and w.cancel(7) is False
    assert w.has(7) is False


@pytest.mark.parametrize("name,ok", [("notes.pdf", True), ("RM0090.PDF", True), ("chapter.md", True), ("readme.txt", True),
                                     ("table.docx", False), ("data.csv", False), ("script.exe", False), ("noext", False), (None, False)])
def test_only_pdf_md_and_txt_can_repeat_a_run(name, ok):
    assert allowed_type(name) is ok
    assert set(ALLOWED_EXT) == {".pdf", ".md", ".txt"}


class _Msg:
    def __init__(self, user_id, file_name, size=1000, uid="uid1"):
        self.from_user = SimpleNamespace(id=user_id)
        self.document = SimpleNamespace(file_name=file_name, file_size=size, file_unique_id=uid, file_id="fid")
        self.replies: list = []

    async def reply(self, text, **kwargs):
        self.replies.append(text)

    async def answer(self, text, **kwargs):
        self.replies.append(text)
        return SimpleNamespace(chat=SimpleNamespace(id=1), message_id=99, edit_text=None)


class _Bot:
    def __init__(self):
        self.downloaded = []

    async def get_file(self, file_id):
        return SimpleNamespace(file_path=f"files/{file_id}")

    async def download_file(self, path, dest):
        self.downloaded.append((path, dest))
        Path(dest).write_bytes(b"%PDF-1.4 test")


def _settings(tmp_path):
    return Settings(telegram_bot_token="test", outputs_dir=str(tmp_path / "outputs"), my_docs_dir=str(tmp_path / "docs"), min_report_chars=20)


def test_a_document_of_another_type_keeps_the_wait_and_gets_a_reply(tmp_path, monkeypatch):
    upload_wait.arm(42, RUN, chat_id=1, prompt_message_id=2)
    called = []

    async def fake_start(*a, **k):
        called.append(a)

    monkeypatch.setattr(research_handler, "start_from_upload", fake_start, raising=False)
    msg = _Msg(42, "table.docx")
    _run(docs_handler._repeat_with_upload(msg, _Bot(), _settings(tmp_path), None, {}, None, None, upload_wait.get(42)))
    assert called == [] and upload_wait.has(42)  # the wait goes on
    assert "PDF, MD или TXT" in msg.replies[0]
    upload_wait.cancel(42)


def test_a_pdf_is_saved_under_outputs_and_the_repeat_starts_with_it(tmp_path, monkeypatch):
    upload_wait.arm(43, RUN, chat_id=1, prompt_message_id=2)
    started = {}

    async def fake_start(message, bot, settings, runner, user_configs, store, state, pending, rel_path):
        started.update(run=pending.run_id, rel=rel_path)

    monkeypatch.setattr(research_handler, "start_from_upload", fake_start)
    bot = _Bot()
    settings = _settings(tmp_path)
    _run(docs_handler._repeat_with_upload(_Msg(43, "RM0090.pdf"), bot, settings, None, {}, None, None, upload_wait.get(43)))
    assert started["run"] == RUN
    assert started["rel"].startswith("../outputs/uploads/") and started["rel"].endswith("/RM0090.pdf")
    saved = Path(settings.outputs_dir) / started["rel"].split("outputs/", 1)[1]
    assert saved.read_bytes() == b"%PDF-1.4 test"
    assert not upload_wait.has(43)  # the wait is taken


def test_a_file_above_the_limit_keeps_the_wait(tmp_path):
    upload_wait.arm(44, RUN, chat_id=1, prompt_message_id=2)
    settings = _settings(tmp_path)
    msg = _Msg(44, "big.pdf", size=settings.upload_max_mb * 1024 * 1024 + 1)
    _run(docs_handler._repeat_with_upload(msg, _Bot(), settings, None, {}, None, None, upload_wait.get(44)))
    assert upload_wait.has(44) and "больше" in msg.replies[0]
    upload_wait.cancel(44)


def test_the_cancel_button_and_the_command_drop_the_wait(tmp_path):
    upload_wait.arm(45, RUN, chat_id=1, prompt_message_id=2)
    cb = SimpleNamespace(from_user=SimpleNamespace(id=45), data=UPLOAD_CANCEL, answered=[], answer=None, message=SimpleNamespace(edit_reply_markup=None))

    async def answer(text="", **kwargs):
        cb.answered.append(text)

    async def edit(**kwargs):
        return None

    cb.answer = answer
    cb.message.edit_reply_markup = edit
    _run(research_handler.cb_upload_cancel(cb))
    assert not upload_wait.has(45) and cb.answered == ["Ожидание файла отменено."]

    upload_wait.arm(45, RUN, chat_id=1, prompt_message_id=2)
    msg = SimpleNamespace(from_user=SimpleNamespace(id=45), replies=[])

    async def reply(text, **kwargs):
        msg.replies.append(text)

    msg.reply = reply
    _run(cmd_cancel(msg, state=SimpleNamespace(clear=lambda: None), runner=SimpleNamespace(is_running=lambda u: False)))
    assert not upload_wait.has(45) and "отменено" in msg.replies[0]


# ---- the repeat -----------------------------------------------------------------------------------------------------------------------------------------------


class _Store:
    def __init__(self, request):
        self.request = request

    async def get_run(self, run_id):
        return SimpleNamespace(run_id=run_id, request=self.request)


class _CB:
    def __init__(self, user_id, data):
        self.from_user = SimpleNamespace(id=user_id)
        self.data = data
        self.answers = []
        self.message = SimpleNamespace(
            chat=SimpleNamespace(id=1), message_id=5,
            edit_text=self._noop, edit_reply_markup=self._noop, answer=self._msg,
        )

    async def _noop(self, *a, **k):
        return None

    async def _msg(self, text, **kwargs):
        self.answers.append(text)
        return SimpleNamespace(chat=SimpleNamespace(id=1), message_id=6)

    async def answer(self, text="", show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


PARENT = {"query": "PostgreSQL WAL internals: record format", "profile_id": "systems", "tone": "Analytical", "report_type": "research_report",
          "report_source": "web"}


def test_repeat_and_compare_starts_the_same_topic_with_repeat_of(monkeypatch, tmp_path):
    captured = {}

    async def fake_start(callback, state, bot, settings, runner, user_configs, store, **kwargs):
        captured.update(user_configs[callback.from_user.id])

    monkeypatch.setattr(research_handler, "cb_start_research", fake_start)
    configs = {}
    cb = _CB(50, f"{REPEAT_COMPARE_PREFIX}{RUN}")
    _run(research_handler.cb_repeat_compare(cb, state=None, bot=None, settings=_settings(tmp_path), runner=None, user_configs=configs,
                                                 store=_Store(PARENT)))
    assert captured["query"] == PARENT["query"] and captured["repeat_of"] == RUN
    assert captured["report_source"] == "web" and captured["profile"] == "systems"


def test_repeat_of_an_unknown_run_is_an_alert_not_a_start(tmp_path):
    cb = _CB(51, f"{REPEAT_COMPARE_PREFIX}{RUN}")
    _run(research_handler.cb_repeat_compare(cb, state=None, bot=None, settings=_settings(tmp_path), runner=None, user_configs={},
                                                 store=_Store(None)))
    assert cb.answers and cb.answers[0][1] is True


def test_a_busy_slot_answers_busy_and_starts_nothing(tmp_path):
    class BusyRunner:
        def try_reserve(self, user_id):
            return False

    cb = _CB(52, f"{REPEAT_COMPARE_PREFIX}{RUN}")
    configs = {52: {"query": PARENT["query"], "repeat_of": RUN, "report_source": "web"}}
    _run(research_handler.cb_start_research(cb, state=None, bot=None, settings=_settings(tmp_path), runner=BusyRunner(),
                                                 user_configs=configs, store=None))
    assert cb.answers and cb.answers[0][1] is True and "уже запущено" in cb.answers[0][0]


def test_the_run_of_a_button_uses_the_same_request_fields_as_the_command_line(tmp_path):
    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="q", repeat_of=RUN, extra_document="../outputs/uploads/x/a.pdf")
    assert req.repeat_of == RUN and req.extra_document == "../outputs/uploads/x/a.pdf"


def test_a_run_with_a_file_is_hybrid_with_the_users_documents_and_the_file(tmp_path):
    settings = _settings(tmp_path)
    Path(settings.my_docs_dir).mkdir(parents=True)
    (Path(settings.my_docs_dir) / "notes.md").write_text("note")
    runner = ResearchRunner(settings=settings, gptr_client=None)
    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="q", report_source="web", extra_document="../outputs/uploads/t/a.pdf")
    plan = runner._library_plan(req)
    assert plan.report_source == "hybrid"
    assert plan.document_files == ["notes.md", "../outputs/uploads/t/a.pdf"]


# ---- MP-52 review: a start from a card does not touch the card --------------------------------------------------------------------------------------


class _CardMessage:
    """The bot's own message with the card: it counts every edit; answer() sends a new message (the status)."""

    def __init__(self):
        self.text = "📋 Карточка отчёта"
        self.edits: list = []
        self.reply_markup_edits: list = []
        self.answered: list = []
        self.chat = SimpleNamespace(id=1)
        self.message_id = 77

    async def edit_text(self, text, **kwargs):
        self.edits.append(text)
        return SimpleNamespace(message_id=77, chat=self.chat)

    async def edit_reply_markup(self, reply_markup=None):
        self.reply_markup_edits.append(reply_markup)

    async def answer(self, text, **kwargs):
        self.answered.append(text)
        return SimpleNamespace(message_id=88, chat=self.chat)


class _CardCallback:
    def __init__(self, user_id, message):
        self.from_user = SimpleNamespace(id=user_id)
        self.message = message
        self.data = "dp:x:0"
        self.alerts: list = []
        self.answers: list = []

    async def answer(self, text="", show_alert=False, **kwargs):
        if show_alert:
            self.alerts.append(text)
        else:
            self.answers.append(text)


class _FreeRunner:
    def __init__(self, free=True):
        self.free = free
        self.tasks: list = []

    def try_reserve(self, user_id):
        return self.free

    def set_task(self, user_id, task):
        self.tasks.append(task)

    def remove_task(self, user_id):
        return None


class _State:
    async def set_state(self, *a, **k):
        return None


async def _noop_flow(**kwargs):
    return None


def _start(monkeypatch, card, runner, status_new_message):
    monkeypatch.setattr(research_handler, "execute_research_flow", _noop_flow)
    configs = {card.user_id if hasattr(card, "user_id") else 60: {"query": "PostgreSQL WAL internals", "profile": "systems",
                                                                   "tone": "Analytical", "report_type": "research_report",
                                                                   "report_source": "web"}}
    cb = _CardCallback(60, card)
    kwargs = {"status_new_message": True} if status_new_message else {}
    _run(research_handler.cb_start_research(cb, state=_State(), bot=None, settings=_settings(Path("/tmp")), runner=runner,
                                           user_configs=configs, store=None, **kwargs))
    return cb


def test_a_start_from_a_card_sends_the_status_as_a_new_message_and_the_card_stays(monkeypatch):
    card = _CardMessage()
    cb = _start(monkeypatch, card, _FreeRunner(), status_new_message=True)
    assert card.edits == [] and card.reply_markup_edits == []  # the card and its buttons are untouched
    assert len(card.answered) == 1 and "Исследование запущено" in card.answered[0]
    assert cb.answers  # the callback itself is answered


def test_a_start_from_the_configurator_still_edits_its_own_message(monkeypatch):
    card = _CardMessage()
    _start(monkeypatch, card, _FreeRunner(), status_new_message=False)
    assert len(card.edits) == 1 and "Исследование запущено" in card.edits[0]  # the configurator's message, as before
    assert len(card.reply_markup_edits) == 1  # its keyboard is removed, as before


def test_a_busy_slot_from_a_card_changes_nothing_on_the_card(monkeypatch):
    card = _CardMessage()
    cb = _start(monkeypatch, card, _FreeRunner(free=False), status_new_message=True)
    assert card.edits == [] and card.reply_markup_edits == [] and card.answered == []
    assert cb.alerts and "уже запущено" in cb.alerts[0]


def test_the_deepen_and_the_repeat_buttons_start_from_the_card_with_the_new_message_flag(monkeypatch, tmp_path):
    seen = []

    async def fake_start(callback, state, bot, settings, runner, user_configs, store, **kwargs):
        seen.append(kwargs.get("status_new_message"))

    monkeypatch.setattr(research_handler, "cb_start_research", fake_start)
    cb = _CB(61, f"{REPEAT_COMPARE_PREFIX}{RUN}")
    _run(research_handler.cb_repeat_compare(cb, state=None, bot=None, settings=_settings(tmp_path), runner=None, user_configs={},
                                          store=_Store(PARENT)))
    assert seen == [True]
    seen.clear()
    from app.domain.models import RunRecord  # noqa: F401  (the deepen handler reads the parent from the store)

    class _DeepStore(_Store):
        async def get_run(self, run_id):
            return SimpleNamespace(run_id=run_id, request=PARENT, quality={"deepen": ["LSN"]})

    cb2 = _CB(62, f"dp:{RUN}:0")
    _run(research_handler.cb_deepen(cb2, state=None, bot=None, settings=_settings(tmp_path), runner=None, user_configs={},
                                  store=_DeepStore(PARENT)))
    assert seen == [True]
