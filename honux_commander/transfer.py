"""Copy / move between any two backends (local<->local, local<->s3, s3<->s3)."""

from __future__ import annotations

import os
import shutil
from typing import Callable

from .backends import Backend, Entry, LocalBackend, S3Backend, split_s3

# progress(done_bytes, total_bytes, current_item_label)
Progress = Callable[[int, int, str], None]


class TransferError(Exception):
    pass


def _is_inside(src: Backend, entry: Entry, dst: Backend, dst_dir: str) -> bool:
    """True if dst_dir is the entry itself or inside it (copying a folder into itself)."""
    if src.kind != dst.kind or not entry.is_dir:
        return False
    if src.kind == "local":
        a = os.path.realpath(entry.path)
        b = os.path.realpath(dst_dir)
        return b == a or b.startswith(a.rstrip(os.sep) + os.sep)
    return dst_dir.startswith(entry.path)


def _same_place(src: Backend, entry: Entry, dst: Backend, dst_dir: str) -> bool:
    if src.kind != dst.kind:
        return False
    target = dst.join_rel(dst_dir, entry.name)
    if src.kind == "local":
        return os.path.realpath(target) == os.path.realpath(entry.path)
    return target.rstrip("/") == entry.path.rstrip("/")


def copy_entries(src: Backend, entries: list[Entry], dst: Backend, dst_dir: str,
                 progress: Progress | None = None, overwrite: bool = True) -> int:
    """Copy entries (files or folders, recursively) into dst_dir. Returns file count."""
    if not dst.can_write(dst_dir):
        raise TransferError("Cannot copy here: open a bucket first")
    for e in entries:
        if e.is_bucket:
            raise TransferError("Copying whole buckets is not supported; open the bucket first")
        if _is_inside(src, e, dst, dst_dir):
            raise TransferError(f"Cannot copy '{e.name}' into itself")
        if _same_place(src, e, dst, dst_dir):
            raise TransferError(f"Source and destination are the same: {e.name}")

    plan = [item for e in entries for item in src.walk(e)]
    total = sum(i.size for i in plan) or 1
    done = 0
    count = 0
    for item in plan:
        target = dst.join_rel(dst_dir, item.rel)
        if item.is_dir:
            _make_dir(dst, target)
            continue
        if not overwrite and _exists(dst, target):
            raise TransferError(f"Already exists: {dst.display(target)}")

        base = done

        def cb(n: int, _label=item.rel) -> None:
            nonlocal done
            done += n
            if progress:
                progress(done, total, _label)

        _copy_file(src, item.path, dst, target, cb)
        done = base + item.size
        count += 1
        if progress:
            progress(done, total, item.rel)
    return count


def move_entries(src: Backend, entries: list[Entry], dst: Backend, dst_dir: str,
                 progress: Progress | None = None) -> int:
    if isinstance(src, LocalBackend) and isinstance(dst, LocalBackend):
        for e in entries:
            if _is_inside(src, e, dst, dst_dir):
                raise TransferError(f"Cannot move '{e.name}' into itself")
            if _same_place(src, e, dst, dst_dir):
                raise TransferError(f"Source and destination are the same: {e.name}")
        for e in entries:
            shutil.move(e.path, os.path.join(dst_dir, e.name))
        return len(entries)
    n = copy_entries(src, entries, dst, dst_dir, progress)
    for e in entries:
        src.delete(e)
    return n


def _make_dir(dst: Backend, target: str) -> None:
    if isinstance(dst, LocalBackend):
        os.makedirs(target, exist_ok=True)
    else:
        bucket, key = split_s3(target)
        dst.client.put_object(Bucket=bucket, Key=key.rstrip("/") + "/", Body=b"")


def _exists(dst: Backend, target: str) -> bool:
    if isinstance(dst, LocalBackend):
        return os.path.exists(target)
    bucket, key = split_s3(target)
    try:
        dst.client.head_object(Bucket=bucket, Key=key)
        return True
    except Exception:
        return False


def _copy_file(src: Backend, src_path: str, dst: Backend, dst_path: str,
               cb: Callable[[int], None]) -> None:
    if isinstance(src, LocalBackend) and isinstance(dst, LocalBackend):
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.copy2(src_path, dst_path)
    elif isinstance(src, LocalBackend) and isinstance(dst, S3Backend):
        bucket, key = split_s3(dst_path)
        dst.client.upload_file(src_path, bucket, key, Callback=cb)
    elif isinstance(src, S3Backend) and isinstance(dst, LocalBackend):
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        bucket, key = split_s3(src_path)
        src.client.download_file(bucket, key, dst_path, Callback=cb)
    elif isinstance(src, S3Backend) and isinstance(dst, S3Backend):
        sb, sk = split_s3(src_path)
        db, dk = split_s3(dst_path)
        dst.client.copy({"Bucket": sb, "Key": sk}, db, dk, Callback=cb)
    else:  # pragma: no cover
        raise TransferError("unsupported backend combination")
