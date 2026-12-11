import os

import boto3
import pytest
from moto import mock_aws

from honux_commander.backends import Entry, LocalBackend, S3Backend
from honux_commander.transfer import TransferError, copy_entries, move_entries


@pytest.fixture
def s3():
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="bkt")
        for key in ["a.txt", "docs/readme.md", "docs/sub/deep.log", "empty/"]:
            client.put_object(Bucket="bkt", Key=key, Body=b"x" * 10)
        yield S3Backend(client=client)


@pytest.fixture
def local(tmp_path):
    (tmp_path / "src" / "nested").mkdir(parents=True)
    (tmp_path / "src" / "one.txt").write_text("hello")
    (tmp_path / "src" / "nested" / "two.log").write_text("world!")
    (tmp_path / "src" / "blank").mkdir()
    (tmp_path / "dst").mkdir()
    return LocalBackend(), tmp_path


def names(entries):
    return sorted(e.name + ("/" if e.is_dir else "") for e in entries)


def find(entries, name):
    return next(e for e in entries if e.name == name)


def test_s3_list_and_parent(s3):
    assert names(s3.list("")) == ["bkt/"]
    assert names(s3.list("bkt/")) == ["a.txt", "docs/", "empty/"]
    assert names(s3.list("bkt/docs/")) == ["readme.md", "sub/"]
    assert names(s3.list("bkt/empty/")) == []  # folder marker hidden
    assert s3.parent("bkt/docs/sub/") == "bkt/docs/"
    assert s3.parent("bkt/") == ""
    assert s3.parent("") is None


def test_s3_mkdir_delete(s3):
    s3.mkdir("bkt/docs/", "new")
    assert "new/" in names(s3.list("bkt/docs/"))
    docs = find(s3.list("bkt/"), "docs")
    s3.delete(docs)
    assert names(s3.list("bkt/")) == ["a.txt", "empty/"]
    with pytest.raises(PermissionError):
        s3.delete(s3.list("")[0])


def test_s3_search(s3):
    res = list(s3.search("bkt/", "*.log"))
    assert [e.label for e in res] == ["docs/sub/deep.log"]
    res = list(s3.search("bkt/", "sub"))
    assert [(e.label, e.is_dir) for e in res] == [("docs/sub/", True)]
    res = list(s3.search("bkt/docs/", "READ"))
    assert [e.path for e in res] == ["bkt/docs/readme.md"]


def test_local_search(local):
    lb, tmp = local
    res = list(lb.search(str(tmp / "src"), "*.log"))
    assert [e.label for e in res] == [os.path.join("nested", "two.log")]


def test_upload_download_roundtrip(s3, local):
    lb, tmp = local
    src = find(lb.list(str(tmp)), "src")
    n = copy_entries(lb, [src], s3, "bkt/up/")
    assert n == 2
    assert names(s3.list("bkt/up/src/")) == ["blank/", "nested/", "one.txt"]

    folder = find(s3.list("bkt/up/"), "src")
    copy_entries(s3, [folder], lb, str(tmp / "dst"))
    assert (tmp / "dst" / "src" / "nested" / "two.log").read_text() == "world!"
    assert (tmp / "dst" / "src" / "blank").is_dir()


def test_progress_reports_total(s3, local):
    lb, tmp = local
    seen = []
    one = find(lb.list(str(tmp / "src")), "one.txt")
    copy_entries(lb, [one], s3, "bkt/", lambda d, t, l: seen.append((d, t)))
    assert seen[-1] == (5, 5)


def test_s3_move_between_prefixes(s3):
    a = find(s3.list("bkt/"), "a.txt")
    move_entries(s3, [a], s3, "bkt/docs/")
    assert "a.txt" not in names(s3.list("bkt/"))
    assert "a.txt" in names(s3.list("bkt/docs/"))


def test_refuse_same_place_and_into_self(s3, local):
    docs = find(s3.list("bkt/"), "docs")
    with pytest.raises(TransferError):
        move_entries(s3, [docs], s3, "bkt/")  # would delete source after copying onto itself
    with pytest.raises(TransferError):
        copy_entries(s3, [docs], s3, "bkt/docs/sub/")
    lb, tmp = local
    src = find(lb.list(str(tmp)), "src")
    with pytest.raises(TransferError):
        move_entries(lb, [src], lb, str(tmp / "src" / "nested"))
    with pytest.raises(TransferError):
        copy_entries(lb, [src], s3, "")  # bucket list is not writable


def test_local_move(local):
    lb, tmp = local
    one = find(lb.list(str(tmp / "src")), "one.txt")
    move_entries(lb, [one], lb, str(tmp / "dst"))
    assert (tmp / "dst" / "one.txt").exists()
    assert not (tmp / "src" / "one.txt").exists()


def test_local_rename(local):
    lb, tmp = local
    src = tmp / "src"
    one = find(lb.list(str(src)), "one.txt")
    new = lb.rename(one, "uno.txt")
    assert new == str(src / "uno.txt") and (src / "uno.txt").read_text() == "hello"
    nested = find(lb.list(str(src)), "nested")
    lb.rename(nested, "deep")
    assert (src / "deep" / "two.log").read_text() == "world!"
    blank = find(lb.list(str(src)), "blank")
    with pytest.raises(FileExistsError):
        lb.rename(blank, "deep")
    for bad in ("", "..", "a/b"):
        with pytest.raises(ValueError):
            lb.rename(blank, bad)
    # case-only rename
    lb.rename(find(lb.list(str(src)), "uno.txt"), "UNO.txt")
    assert "UNO.txt" in os.listdir(src)


def test_s3_rename_file_and_folder(s3):
    c = s3.client
    a = find(s3.list("bkt/"), "a.txt")
    assert s3.rename(a, "b.txt") == "bkt/b.txt"
    assert names(s3.list("bkt/")) == ["b.txt", "docs/", "empty/"]

    docs = find(s3.list("bkt/"), "docs")
    assert s3.rename(docs, "manual") == "bkt/manual/"
    keys = sorted(o["Key"] for o in c.list_objects_v2(Bucket="bkt")["Contents"])
    assert keys == ["b.txt", "empty/", "manual/readme.md", "manual/sub/deep.log"]

    empty = find(s3.list("bkt/"), "empty")
    s3.rename(empty, "void")
    assert names(s3.list("bkt/")) == ["b.txt", "manual/", "void/"]

    # collisions: file vs folder of the same name, either way
    b = find(s3.list("bkt/"), "b.txt")
    with pytest.raises(FileExistsError):
        s3.rename(b, "manual")
    with pytest.raises(FileExistsError):
        s3.rename(find(s3.list("bkt/"), "void"), "b.txt")
    with pytest.raises(PermissionError):
        s3.rename(s3.list("")[0], "other")
