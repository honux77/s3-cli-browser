import asyncio
import json

from honux_commander.app import CommanderApp
from honux_commander.session import Session, existing_dir, load_session, save_session, session_file


async def settle(pilot, cond, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause()
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


def run_app(app, body):
    async def run():
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, lambda: left.entries and right.entries)
            await body(pilot, left, right)

    asyncio.run(run())


def test_session_roundtrip_and_bad_files(tmp_path):
    f = tmp_path / "s.json"
    assert load_session(f) is None
    save_session(Session("/a", "s3://bkt/x/", "right"), f)
    assert load_session(f) == Session("/a", "s3://bkt/x/", "right")
    f.write_text("{not json")
    assert load_session(f) is None
    f.write_text(json.dumps({"left": "/a"}))
    assert load_session(f) is None


def test_existing_dir(tmp_path):
    (tmp_path / "a").mkdir()
    assert existing_dir(str(tmp_path / "a")) == str(tmp_path / "a")
    assert existing_dir(str(tmp_path / "a" / "gone" / "deeper")) == str(tmp_path / "a")


def test_quit_saves_and_next_start_restores(tmp_path, monkeypatch):
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    monkeypatch.chdir(tmp_path)

    async def first(pilot, left, right):
        left.load(str(tmp_path / "one"))
        await settle(pilot, lambda: left.path == str(tmp_path / "one"))
        await pilot.press("tab")
        right.load(str(tmp_path / "two"))
        await settle(pilot, lambda: right.path == str(tmp_path / "two"))
        await pilot.press("q")

    run_app(CommanderApp(), first)
    assert load_session() == Session(str(tmp_path / "one"), str(tmp_path / "two"), "right")

    async def second(pilot, left, right):
        assert left.path == str(tmp_path / "one") and right.path == str(tmp_path / "two")
        assert app.active is right

    app = CommanderApp()
    run_app(app, second)


def test_restore_falls_back_when_folder_was_deleted(tmp_path):
    save_session(Session(str(tmp_path / "gone" / "sub"), str(tmp_path), "left"))

    async def body(pilot, left, right):
        assert left.path == right.path == str(tmp_path)

    run_app(CommanderApp(), body)


def test_argument_opens_folder_in_both_panels_and_skips_restore(tmp_path):
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "f.txt").write_text("x")
    save_session(Session("/", "/", "right"))

    async def body(pilot, left, right):
        assert left.path == right.path == str(tmp_path / "proj")
        assert app.active is left

    app = CommanderApp(str(tmp_path / "proj"))
    run_app(app, body)

    # a file argument opens its folder
    app = CommanderApp(str(tmp_path / "proj" / "f.txt"))
    run_app(app, body)


def test_no_restore_starts_in_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    save_session(Session("/", "/", "left"))

    async def body(pilot, left, right):
        assert left.path == right.path == str(tmp_path)

    run_app(CommanderApp(restore=False), body)
    assert session_file().exists()
