"""Safe ZIP expansion for uploaded invoice bundles.

ZIP files are untrusted input. Protections:

- maximum number of entries;
- per-entry and total size limits enforced on the bytes actually
  decompressed (the sizes declared in the ZIP header can be forged);
- no absolute paths, drive letters or ".." components;
- no encrypted entries and no nested ZIPs;
- only PDF / PNG / JPEG content is kept, detected by content, not by name.

Skipped entries are returned with a reason code, so the caller can report
them (translated) to the user.
"""

import io
import posixpath
import re
import zipfile

from .files import sniff_mime_type

ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06")

# Reason codes for skipped entries.
SKIP_HIDDEN = "hidden"
SKIP_UNSAFE_PATH = "unsafe_path"
SKIP_ENCRYPTED = "encrypted"
SKIP_TOO_LARGE = "too_large"
SKIP_NESTED_ZIP = "nested_zip"
SKIP_UNSUPPORTED = "unsupported_type"
SKIP_CORRUPT = "corrupt"


class ArchiveError(Exception):
    """The whole archive is rejected. ``code`` says why."""

    def __init__(self, code, limit=None):
        super().__init__(code)
        self.code = code
        self.limit = limit


def is_zip(data):
    return bool(data) and data[:4] in ZIP_SIGNATURES


def _unsafe(name):
    parts = name.split("/")
    return name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts


def extract_zip(data, max_entries, max_entry_size, max_total_size):
    """Expand ``data`` and return ``(members, skipped)``.

    ``members`` is a list of ``(name, content, mime_type)`` with only the base
    file name (folders are dropped). ``skipped`` is a list of ``(name, code)``.
    Raises ArchiveError("invalid" | "too_many_entries" | "total_too_large").
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError):
        raise ArchiveError("invalid") from None
    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > max_entries:
        raise ArchiveError("too_many_entries", max_entries)

    members, skipped, total = [], [], 0
    for info in infos:
        name = info.filename.replace("\\", "/")
        base = posixpath.basename(name)
        if base.startswith(".") or name.startswith("__MACOSX/"):
            skipped.append((name, SKIP_HIDDEN))
            continue
        if _unsafe(name):
            skipped.append((name, SKIP_UNSAFE_PATH))
            continue
        if info.flag_bits & 0x1:
            skipped.append((name, SKIP_ENCRYPTED))
            continue
        if info.file_size > max_entry_size:
            skipped.append((name, SKIP_TOO_LARGE))
            continue
        try:
            with archive.open(info) as member:
                content = member.read(max_entry_size + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
            skipped.append((name, SKIP_CORRUPT))
            continue
        if len(content) > max_entry_size:
            skipped.append((name, SKIP_TOO_LARGE))
            continue
        total += len(content)
        if total > max_total_size:
            raise ArchiveError("total_too_large", max_total_size)
        if is_zip(content):
            skipped.append((name, SKIP_NESTED_ZIP))
            continue
        mime_type = sniff_mime_type(content)
        if not mime_type:
            skipped.append((name, SKIP_UNSUPPORTED))
            continue
        members.append((base, content, mime_type))
    return members, skipped
