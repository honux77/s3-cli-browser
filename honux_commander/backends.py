"""Storage backends: local filesystem and S3, behind one small interface.

Paths are plain strings:
  * local: absolute filesystem paths ("/Users/me/docs")
  * s3:    "" for the bucket list, "bucket/" for a bucket root,
           "bucket/a/b/" for a prefix ("folder"), "bucket/a/b/file.txt" for an object
"""

from __future__ import annotations

import fnmatch
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator


@dataclass
class Entry:
    name: str  # basename (no trailing slash)
    path: str  # full backend path
    is_dir: bool
    size: int | None = None
    mtime: datetime | None = None
    label: str | None = None  # display name (e.g. relative path in search results)
    is_bucket: bool = False

    @property
    def display(self) -> str:
        return self.label or self.name


@dataclass
class WalkItem:
    rel: str  # path relative to the walked entry's parent, "/"-separated
    path: str  # full backend path
    size: int
    is_dir: bool = False  # only emitted for empty directories / folder markers


def _matcher(pattern: str):
    pat = pattern.lower()
    if any(c in pat for c in "*?["):
        return lambda name: fnmatch.fnmatch(name.lower(), pat)
    return lambda name: pat in name.lower()


def check_new_name(name: str) -> str:
    """Validate a new basename for rename; returns it stripped or raises ValueError."""
    name = name.strip()
    if not name or name in (".", ".."):
        raise ValueError("Invalid name")
    if "/" in name or (os.sep != "/" and os.sep in name):
        raise ValueError("Name must not contain '/'")
    return name


def safe_cwd() -> str:
    """os.getcwd(), or — if the working directory was deleted — the nearest existing
    ancestor of $PWD (falling back to the home directory)."""
    try:
        return os.getcwd()
    except OSError:
        pass
    cand = os.environ.get("PWD") or os.path.expanduser("~")
    while cand and not os.path.isdir(cand):
        parent = os.path.dirname(cand.rstrip(os.sep))
        if parent == cand:
            break
        cand = parent
    return cand if cand and os.path.isdir(cand) else os.path.expanduser("~")


class Backend:
    kind: str = ""

    def root(self) -> str: ...
    def list(self, path: str) -> list[Entry]: ...
    def parent(self, path: str) -> str | None: ...
    def display(self, path: str) -> str: ...
    def mkdir(self, path: str, name: str) -> str: ...
    def delete(self, entry: Entry) -> None: ...
    def rename(self, entry: Entry, new_name: str) -> str: ...
    def search(self, path: str, pattern: str) -> Iterator[Entry]: ...
    def walk(self, entry: Entry) -> Iterator[WalkItem]: ...
    def join_rel(self, path: str, rel: str) -> str: ...
    def read_bytes(self, path: str) -> bytes: ...
    def can_write(self, path: str) -> bool:
        return True


# --------------------------------------------------------------------------- local


class LocalBackend(Backend):
    kind = "local"

    def root(self) -> str:
        return safe_cwd()

    def list(self, path: str) -> list[Entry]:
        entries = []
        with os.scandir(path) as it:
            for de in it:
                try:
                    st = de.stat()
                    is_dir = de.is_dir()
                except OSError:
                    continue
                entries.append(
                    Entry(
                        name=de.name,
                        path=de.path,
                        is_dir=is_dir,
                        size=None if is_dir else st.st_size,
                        mtime=datetime.fromtimestamp(st.st_mtime),
                    )
                )
        return entries

    def parent(self, path: str) -> str | None:
        p = os.path.dirname(path.rstrip(os.sep)) or os.sep
        return None if p == path else p

    def display(self, path: str) -> str:
        home = os.path.expanduser("~")
        return "~" + path[len(home):] if path.startswith(home) else path

    def mkdir(self, path: str, name: str) -> str:
        new = os.path.join(path, name)
        os.makedirs(new, exist_ok=False)
        return new

    def delete(self, entry: Entry) -> None:
        if entry.is_dir and not os.path.islink(entry.path):
            shutil.rmtree(entry.path)
        else:
            os.remove(entry.path)

    def rename(self, entry: Entry, new_name: str) -> str:
        """Rename in place (same directory). Returns the new path."""
        new_name = check_new_name(new_name)
        parent = os.path.dirname(entry.path.rstrip(os.sep))
        new = os.path.join(parent, new_name)
        if new == entry.path:
            return new
        # allow case-only renames on case-insensitive filesystems (a.txt -> A.txt)
        same_file = os.path.lexists(new) and new_name.lower() == entry.name.lower()
        if os.path.lexists(new) and not same_file:
            raise FileExistsError(f"Already exists: {new_name}")
        os.rename(entry.path, new)
        return new

    def search(self, path: str, pattern: str) -> Iterator[Entry]:
        match = _matcher(pattern)
        for dirpath, dirnames, filenames in os.walk(path):
            for name, is_dir in [(d, True) for d in dirnames] + [(f, False) for f in filenames]:
                if not match(name):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                yield Entry(
                    name=name,
                    path=full,
                    is_dir=is_dir,
                    size=None if is_dir else st.st_size,
                    mtime=datetime.fromtimestamp(st.st_mtime),
                    label=os.path.relpath(full, path),
                )

    def walk(self, entry: Entry) -> Iterator[WalkItem]:
        if not entry.is_dir:
            yield WalkItem(entry.name, entry.path, os.path.getsize(entry.path))
            return
        base = os.path.dirname(entry.path.rstrip(os.sep))
        for dirpath, dirnames, filenames in os.walk(entry.path):
            rel_dir = os.path.relpath(dirpath, base).replace(os.sep, "/")
            if not dirnames and not filenames:
                yield WalkItem(rel_dir, dirpath, 0, is_dir=True)
            for f in filenames:
                full = os.path.join(dirpath, f)
                yield WalkItem(f"{rel_dir}/{f}", full, os.path.getsize(full))

    def join_rel(self, path: str, rel: str) -> str:
        return os.path.join(path, *rel.split("/"))

    def read_bytes(self, path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()


# --------------------------------------------------------------------------- s3


def split_s3(path: str) -> tuple[str, str]:
    bucket, _, key = path.partition("/")
    return bucket, key


class S3Backend(Backend):
    kind = "s3"

    def __init__(self, profile: str | None = None, region: str | None = None,
                 endpoint_url: str | None = None, client=None):
        if client is None:
            import boto3

            session = boto3.Session(profile_name=profile, region_name=region)
            client = session.client("s3", endpoint_url=endpoint_url)
        self.client = client

    def root(self) -> str:
        return ""

    def list(self, path: str) -> list[Entry]:
        if path == "":
            resp = self.client.list_buckets()
            return [
                Entry(name=b["Name"], path=b["Name"] + "/", is_dir=True,
                      mtime=b.get("CreationDate"), is_bucket=True)
                for b in resp.get("Buckets", [])
            ]
        bucket, prefix = split_s3(path)
        entries: list[Entry] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix, Delimiter="/"):
            for cp in page.get("CommonPrefixes", []):
                p = cp["Prefix"]
                entries.append(Entry(name=p[len(prefix):].rstrip("/"), path=f"{bucket}/{p}", is_dir=True))
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key == prefix:  # folder marker for the current prefix
                    continue
                entries.append(
                    Entry(name=key[len(prefix):], path=f"{bucket}/{key}", is_dir=False,
                          size=obj["Size"], mtime=obj.get("LastModified"))
                )
        return entries

    def parent(self, path: str) -> str | None:
        if path == "":
            return None
        bucket, key = split_s3(path)
        key = key.rstrip("/")
        if not key:
            return ""
        head, _, _ = key.rpartition("/")
        return f"{bucket}/{head}/" if head else f"{bucket}/"

    def display(self, path: str) -> str:
        return "s3://" + path

    def can_write(self, path: str) -> bool:
        return path != ""

    def mkdir(self, path: str, name: str) -> str:
        name = name.strip("/")
        if path == "":
            region = self.client.meta.region_name
            kwargs = {"Bucket": name}
            if region and region != "us-east-1":
                kwargs["CreateBucketConfiguration"] = {"LocationConstraint": region}
            self.client.create_bucket(**kwargs)
            return name + "/"
        bucket, prefix = split_s3(path)
        key = f"{prefix}{name}/"
        self.client.put_object(Bucket=bucket, Key=key, Body=b"")
        return f"{bucket}/{key}"

    def read_bytes(self, path: str) -> bytes:
        bucket, key = split_s3(path)
        return self.client.get_object(Bucket=bucket, Key=key)["Body"].read()

    def _iter_objects(self, bucket: str, prefix: str):
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            yield from page.get("Contents", [])

    def delete(self, entry: Entry) -> None:
        if entry.is_bucket:
            raise PermissionError("Deleting buckets is not supported")
        bucket, key = split_s3(entry.path)
        if not entry.is_dir:
            self.client.delete_object(Bucket=bucket, Key=key)
            return
        batch: list[dict] = []
        for obj in self._iter_objects(bucket, key):
            batch.append({"Key": obj["Key"]})
            if len(batch) == 1000:
                self._delete_batch(bucket, batch)
                batch = []
        if batch:
            self._delete_batch(bucket, batch)

    def rename(self, entry: Entry, new_name: str) -> str:
        """S3 has no rename: copy every object to the new key, then delete the old ones.
        Returns the new path."""
        if entry.is_bucket:
            raise PermissionError("Renaming buckets is not supported")
        new_name = check_new_name(new_name)
        bucket, key = split_s3(entry.path)
        head = key.rstrip("/").rpartition("/")[0]
        head = head + "/" if head else ""
        new_key = head + new_name + ("/" if entry.is_dir else "")
        if new_key == key:
            return entry.path
        if self._name_taken(bucket, new_key):
            raise FileExistsError(f"Already exists: {new_name}")
        if not entry.is_dir:
            self.client.copy({"Bucket": bucket, "Key": key}, bucket, new_key)
            self.client.delete_object(Bucket=bucket, Key=key)
            return f"{bucket}/{new_key}"
        old_keys = [obj["Key"] for obj in self._iter_objects(bucket, key)]
        for k in old_keys:  # copy everything first so a failure never loses data
            self.client.copy({"Bucket": bucket, "Key": k}, bucket, new_key + k[len(key):])
        for i in range(0, len(old_keys), 1000):
            self._delete_batch(bucket, [{"Key": k} for k in old_keys[i:i + 1000]])
        return f"{bucket}/{new_key}"

    def _name_taken(self, bucket: str, key: str) -> bool:
        """True if a file "key" or a folder "key/" already exists."""
        key = key.rstrip("/")
        resp = self.client.list_objects_v2(Bucket=bucket, Prefix=key + "/", MaxKeys=1)
        if resp.get("KeyCount", 0) > 0:
            return True
        try:
            self.client.head_object(Bucket=bucket, Key=key)
            return True
        except self.client.exceptions.ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def _delete_batch(self, bucket: str, objs: list[dict]) -> None:
        resp = self.client.delete_objects(Bucket=bucket, Delete={"Objects": objs, "Quiet": True})
        errors = resp.get("Errors") or []
        if errors:
            e = errors[0]
            raise RuntimeError(f"delete failed for {e.get('Key')}: {e.get('Message')}")

    def search(self, path: str, pattern: str) -> Iterator[Entry]:
        if path == "":
            raise ValueError("Open a bucket first to search inside it")
        match = _matcher(pattern)
        bucket, prefix = split_s3(path)
        seen_dirs: set[str] = set()
        for obj in self._iter_objects(bucket, prefix):
            key = obj["Key"]
            rel = key[len(prefix):]
            if not rel:
                continue
            parts = rel.rstrip("/").split("/")
            # implicit "folders" along the way
            for i in range(len(parts) - 1 if not key.endswith("/") else len(parts)):
                dir_rel = "/".join(parts[: i + 1]) + "/"
                if dir_rel in seen_dirs:
                    continue
                seen_dirs.add(dir_rel)
                if match(parts[i]):
                    yield Entry(name=parts[i], path=f"{bucket}/{prefix}{dir_rel}", is_dir=True,
                                label=dir_rel)
            if key.endswith("/") or not rel:
                continue
            name = parts[-1]
            if match(name):
                yield Entry(name=name, path=f"{bucket}/{key}", is_dir=False, size=obj["Size"],
                            mtime=obj.get("LastModified"), label=rel)

    def walk(self, entry: Entry) -> Iterator[WalkItem]:
        bucket, key = split_s3(entry.path)
        if not entry.is_dir:
            size = entry.size
            if size is None:
                size = self.client.head_object(Bucket=bucket, Key=key)["ContentLength"]
            yield WalkItem(entry.name, entry.path, size)
            return
        # base = parent prefix of the folder, so rel starts with the folder's own name
        base = key.rstrip("/").rpartition("/")[0]
        base = base + "/" if base else ""
        for obj in self._iter_objects(bucket, key):
            k = obj["Key"]
            rel = k[len(base):]
            if k.endswith("/"):
                yield WalkItem(rel.rstrip("/"), f"{bucket}/{k}", 0, is_dir=True)
            else:
                yield WalkItem(rel, f"{bucket}/{k}", obj["Size"])

    def join_rel(self, path: str, rel: str) -> str:
        return path + rel
