import asyncio
import json
import os

from honux_commander.app import CommanderApp
from honux_commander.bookmarks import Bookmarks
from honux_commander.dialogs import GoDialog


def test_bookmarks_persist(isolated_config):
    bm = Bookmarks()
    assert bm.path == isolated_config / "bookmarks.json"
    assert bm.add("/tmp/a") and bm.add("s3://bkt/logs/")
    assert not bm.add("/tmp/a")
    assert list(Bookmarks()) == ["/tmp/a", "s3://bkt/logs/"]
    assert bm.remove("/tmp/a") and not bm.remove("/tmp/a")
    assert json.loads(bm.path.read_text()) == {"bookmarks": ["s3://bkt/logs/"]}


def test_bookmarks_corrupt_file(isolated_config):
    (isolated_config / "bookmarks.json").write_text("{not json")
    bm = Bookmarks()
    assert list(bm) == [] and bm.load_error


async def settle(pilot, cond, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause()
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


def names(panel):
    return [e.name for e in panel.entries]


def test_bookmark_go_and_swap(tmp_path):
    for d in ("alpha", "beta"):
        (tmp_path / d).mkdir()
    (tmp_path / "alpha" / "inside.txt").write_text("x")
    other = tmp_path / "beta"

    async def run():
        app = CommanderApp(str(tmp_path), str(other))
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, lambda: "alpha" in names(left) and right.path == str(other))

            # b on a folder bookmarks it; b again removes it; b on a file bookmarks the current folder
            left.table.move_cursor(row=names(left).index("alpha"))
            await pilot.press("b")
            assert list(app.bookmarks) == [str(tmp_path / "alpha")]
            await pilot.press("b")
            assert list(app.bookmarks) == []
            await pilot.press("b")
            left.table.move_cursor(row=0)  # ".." -> current folder
            await pilot.press("b")
            assert list(app.bookmarks) == [str(tmp_path / "alpha"), str(tmp_path)]
            assert list(Bookmarks()) == list(app.bookmarks)  # saved to disk

            # g opens the dialog; typing filters, Enter goes to the highlighted bookmark
            await pilot.press("tab")
            await pilot.press("g")
            await settle(pilot, lambda: isinstance(app.screen, GoDialog))
            await pilot.press(*"alph")
            await pilot.pause()
            assert app.screen._rows == [str(tmp_path / "alpha")]
            await pilot.press("enter")
            await settle(pilot, lambda: right.path == str(tmp_path / "alpha") and "inside.txt" in names(right))
            assert "★" in str(right.query_one(".path").render())

            # arrow keys choose among bookmarks; a typed path is offered as the first row
            await pilot.press("g")
            await settle(pilot, lambda: isinstance(app.screen, GoDialog))
            await pilot.press("down", "enter")
            await settle(pilot, lambda: right.path == str(tmp_path))
            await pilot.press("g")
            await settle(pilot, lambda: isinstance(app.screen, GoDialog))
            await pilot.press(*str(other))
            await pilot.pause()
            assert app.screen._rows[0] == str(other)
            await pilot.press("enter")
            await settle(pilot, lambda: right.path == str(other))

            # Ctrl+R in the dialog removes the highlighted bookmark
            await pilot.press("g")
            await settle(pilot, lambda: isinstance(app.screen, GoDialog))
            await pilot.press("ctrl+r", "escape")
            assert list(app.bookmarks) == [str(tmp_path)]

            # Ctrl+U swaps panels, marks and cursor travel with the content, focus follows
            await settle(pilot, lambda: not isinstance(app.screen, GoDialog))
            await pilot.press("tab")
            assert app.active is left
            left.table.move_cursor(row=names(left).index("beta"))
            await pilot.press("space")
            await pilot.press("ctrl+u")
            assert left.path == str(other) and right.path == str(tmp_path)
            assert app.active is right
            assert right.marked == {str(tmp_path / "beta")}
            assert right.current().name == "beta"  # cursor position travels too (last row, stays put)
            assert "★" in str(right.query_one(".path").render())

    asyncio.run(run())


def test_both_panels_start_in_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    async def run():
        app = CommanderApp()
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, lambda: left.entries and right.entries)  # ".." row once loaded
            assert left.backend.kind == right.backend.kind == "local"
            assert left.path == right.path == os.getcwd()

    asyncio.run(run())


def test_loading_bar_shows_for_slow_listing(tmp_path):
    import threading

    from honux_commander.backends import LocalBackend

    gate = threading.Event()

    class SlowBackend(LocalBackend):
        def list(self, path):
            gate.wait(5)
            return super().list(path)

    async def run():
        app = CommanderApp(str(tmp_path))
        async with app.run_test(size=(140, 40)) as pilot:
            left = app.query_one("#left")
            await settle(pilot, lambda: left.entries)
            assert not left.has_class("loading")
            left.backend = SlowBackend()
            left.load(str(tmp_path))
            await settle(pilot, lambda: left.has_class("loading"))  # bar appears after the delay
            gate.set()
            await settle(pilot, lambda: not left.has_class("loading") and left.entries)

    asyncio.run(run())


def test_start_in_deleted_directory(tmp_path, monkeypatch):
    gone = tmp_path / "a" / "b"
    gone.mkdir(parents=True)
    monkeypatch.chdir(gone)
    monkeypatch.setenv("PWD", str(gone))
    os.rmdir(gone)
    os.rmdir(tmp_path / "a")

    async def run():
        app = CommanderApp()
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, lambda: left.entries and right.entries)
            assert os.path.realpath(left.path) == os.path.realpath(right.path) == os.path.realpath(tmp_path)
            assert "no longer exists" in str(app.query_one("#status").render())

    asyncio.run(run())
