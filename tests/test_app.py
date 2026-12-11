import asyncio
import os

import boto3
import pytest
from moto import mock_aws

from honux_commander.app import CommanderApp
from honux_commander.backends import S3Backend


@pytest.fixture
def env(tmp_path):
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
    (tmp_path / "hello.txt").write_text("hi")
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="bkt")
        client.put_object(Bucket="bkt", Key="dir/remote.txt", Body=b"remote")
        yield tmp_path, client


async def settle(pilot, app, cond, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause()
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


def names(panel):
    return [e.name for e in panel.entries]


def test_commander_flow(env):
    tmp, client = env

    async def run():
        app = CommanderApp(str(tmp), "s3://bkt/")
        app._s3 = S3Backend(client=client)
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, app, lambda: "hello.txt" in names(left) and "dir" in names(right))

            # upload hello.txt -> s3://bkt/
            left.table.move_cursor(row=names(left).index("hello.txt"))
            await pilot.press("c")
            await pilot.press("y")
            await settle(pilot, app, lambda: "hello.txt" in names(right))
            assert client.get_object(Bucket="bkt", Key="hello.txt")["Body"].read() == b"hi"

            # switch to right panel, mkdir
            await pilot.press("tab")
            assert app.active is right
            await pilot.press("n")
            await pilot.press(*"newdir", "enter")
            await settle(pilot, app, lambda: "newdir" in names(right))

            # open dir/ and download remote.txt
            right.table.move_cursor(row=names(right).index("dir"))
            await pilot.press("enter")
            await settle(pilot, app, lambda: "remote.txt" in names(right))
            right.table.move_cursor(row=names(right).index("remote.txt"))
            await pilot.press("c", "y")
            await settle(pilot, app, lambda: (tmp / "remote.txt").exists())

            # backspace goes back up, search finds the file
            await pilot.press("backspace")
            await settle(pilot, app, lambda: right.path == "bkt/" and "dir" in names(right))
            await pilot.press("/")
            await pilot.press(*"remote", "enter")
            await settle(pilot, app, lambda: right.search is not None and len(right.entries) == 2)
            assert right.entries[1].label == "dir/remote.txt"
            await pilot.press("escape")
            await settle(pilot, app, lambda: right.search is None and "dir" in names(right))

            # mark two items and delete them
            for n in ("hello.txt", "newdir"):
                right.table.move_cursor(row=names(right).index(n))
                await pilot.press("space")
            assert len(right.selection()) == 2
            await pilot.press("d", "y")
            await settle(pilot, app, lambda: "hello.txt" not in names(right) and "newdir" not in names(right))
            assert "dir" in names(right)

            # toggle the right panel to local
            await pilot.press("s")
            await settle(pilot, app, lambda: right.backend.kind == "local" and right.entries)

    asyncio.run(run())


def test_rename(env):
    tmp, client = env

    async def run():
        app = CommanderApp(str(tmp), "s3://bkt/")
        app._s3 = S3Backend(client=client)
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, app, lambda: "hello.txt" in names(left) and "dir" in names(right))

            # stem is pre-selected: typing replaces "hello" and keeps ".txt"
            left.table.move_cursor(row=names(left).index("hello.txt"))
            await pilot.press("e")
            await pilot.press(*"bye", "enter")
            await settle(pilot, app, lambda: "bye.txt" in names(left))
            assert (tmp / "bye.txt").read_text() == "hi"
            assert left.current().name == "bye.txt"

            # rename an S3 folder
            await pilot.press("tab")
            right.table.move_cursor(row=names(right).index("dir"))
            await pilot.press("e")  # a folder name is fully pre-selected
            await pilot.press(*"folder", "enter")
            await settle(pilot, app, lambda: "folder" in names(right))
            assert client.get_object(Bucket="bkt", Key="folder/remote.txt")["Body"].read() == b"remote"
            assert "dir" not in names(right)

    asyncio.run(run())


def test_open_with_system(env, monkeypatch):
    tmp, client = env
    opened = []
    monkeypatch.setattr("honux_commander.app.open_with_system", opened.append)

    async def run():
        app = CommanderApp(str(tmp), "s3://bkt/")
        app._s3 = S3Backend(client=client)
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            await settle(pilot, app, lambda: "hello.txt" in names(left) and "dir" in names(right))

            # Enter on a local file opens it with the system app
            left.table.move_cursor(row=names(left).index("hello.txt"))
            await pilot.press("enter")
            await pilot.pause()
            assert opened == [str(tmp / "hello.txt")]

            # o opens the current local folder
            await pilot.press("o")
            await pilot.pause()
            assert opened[-1] == str(tmp)

            # nothing is opened from S3
            await pilot.press("tab")
            await pilot.press("o")
            await pilot.pause()
            assert len(opened) == 2

            # Enter on an S3 file shows an info toast instead
            right.table.move_cursor(row=names(right).index("dir"))
            await pilot.press("enter")  # into dir/
            await settle(pilot, app, lambda: "remote.txt" in names(right))
            right.table.move_cursor(row=names(right).index("remote.txt"))
            await pilot.press("enter")
            await pilot.pause()
            assert len(opened) == 2
            assert any("로컬 파일만" in str(n.message) for n in app._notifications)

    asyncio.run(run())


def _png(w=40, h=20) -> bytes:
    import io

    from PIL import Image as PILImage

    buf = io.BytesIO()
    PILImage.new("RGB", (w, h), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_preview_toggle(env):
    tmp, client = env
    (tmp / "pic.png").write_bytes(_png())
    client.put_object(Bucket="bkt", Key="remote.png", Body=_png(30, 30))

    async def run():
        app = CommanderApp(str(tmp), "s3://bkt/")
        app._s3 = S3Backend(client=client)
        async with app.run_test(size=(140, 40)) as pilot:
            left, right = app.query_one("#left"), app.query_one("#right")
            preview = app.preview
            await settle(pilot, app, lambda: "pic.png" in names(left) and "remote.png" in names(right))
            assert not preview.display

            # p: preview replaces the inactive (right) panel
            left.table.move_cursor(row=names(left).index("pic.png"))
            await pilot.press("p")
            await settle(pilot, app, lambda: preview.image.image is not None)
            assert preview.display and not right.display and left.display
            assert preview.image.image.size == (40, 20)
            order = list(app.query_one("#panels").children)
            assert order.index(preview) > order.index(left)  # shown right of the active panel

            # moving to a non-image clears the picture
            left.table.move_cursor(row=names(left).index("hello.txt"))
            await settle(pilot, app, lambda: preview.image.image is None)
            assert preview.shown == ("local", str(tmp / "hello.txt"))

            # Tab: right panel comes back, preview moves to the left side and follows it (S3 image)
            await pilot.press("tab")
            assert app.active is right and right.display and not left.display
            order = list(app.query_one("#panels").children)
            assert order.index(preview) < order.index(right)
            right.table.move_cursor(row=names(right).index("remote.png"))
            await settle(pilot, app, lambda: preview.image.image is not None)
            assert preview.image.image.size == (30, 30)

            # toggle off: both panels back, image released
            await pilot.press("p")
            await pilot.pause()
            assert not preview.display and left.display and right.display
            assert preview.image.image is None

    asyncio.run(run())
