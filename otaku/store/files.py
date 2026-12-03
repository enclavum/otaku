"""The files folder beside the database: what a turn's pictures, a
story's illustrations and a library card's pictures are on disk, and the
card file a card was imported from. A picture is stored as the model
sees it — an illustration as an engine is sent it for a reference — a
raw file as it came, each sealed with the session cipher like every
column that holds the reader's content, under a name a person can read
in a listing:

    pic-0024-20260918-a3f9c1e2.jpg          a turn's picture, by its story's number
    pic-0024-20260918-a3f9c1e2-thumb.jpg    its thumbnail
    crd-0012-20261011-0b7e44d1.png          a library card's picture, by the card's
    crd-0012-20261011-5c1d9e07-orig.charx   the card file it was imported from, as it came
    drw-0024-20261201-0ae05a4d.png          a story's illustration, by the story's number

What it is (`FileType`), its number, the day it was added, and a
four-byte BLAKE2 digest of the bytes as eight hex characters, then a raw
file's mark, then the file's own extension — so the folder sorts into
types and then into days, and the same file added twice under one type
and number on one day is one file. A fork's rows keep the origin's names, so a fork shares
the files by reference, and a card row sent with a card's portrait
shares the card's (`pictures.Attachment` is the row's side). The NAME, extension
included, is what a row carries and what every reader asks by; the
thumbnail's follows from it and is always JPEG. The digest is unkeyed:
under encryption, a holder of the folder who already has a picture can
tell whether it is in there, which is judged not worth a keyed hash's
machinery.

Nothing here knows what a picture is: bytes and a media type in, bytes
out (`add_picture`, `get_picture`) — or, for a raw file, bytes and its
extension (`add_file`, `get_file`); the mark keeps a raw file from ever
being served as a picture. The folder is made on the first write, so a
store without files never has one. Deletion is a `sweep` against what the rows still
reference — `Store.sweep_files` runs it after a story or a card is
deleted and the launch runs it once more, so a crash between the rows
and the files heals on the next run. `Store` opens the folder beside the database it
opens, under the same cipher; the nucleus knows nothing of it.
"""

import hashlib
import os
import secrets
from collections.abc import Iterable
from datetime import datetime
from enum import Enum
from pathlib import Path

from cryptography.exceptions import InvalidTag

from otaku.encryption import Cipher

_DECRYPT_ERRORS = (InvalidTag, ValueError)
_THUMB = "-thumb.jpg"
_ORIG = "-orig"  # a raw file's mark, before its extension
_DIGEST_BYTES = (
    4  # eight hex characters: git's habit for a short id, and enough for one number's day
)
# The extension by media type where the subtype is not it, and the media
# type by extension — what the folder holds is JPEG or PNG, the two
# every engine takes.
_EXTENSIONS = {"image/jpeg": "jpg"}
_MEDIA_TYPES = {".jpg": "image/jpeg", ".png": "image/png"}


class FileType(Enum):
    """What a file is, the first word of its name: a turn's picture,
    numbered by its story; a library card's file, numbered by the card;
    or a drawing, a story's illustration, numbered by the story."""

    STORY = "pic"
    CARD = "crd"
    DRAWING = "drw"


class FileStore:
    def __init__(self, directory: Path, cipher: Cipher) -> None:
        self._dir = directory
        self._cipher = cipher

    def add_picture(
        self,
        file_type: FileType,
        number: int,
        data: bytes,
        media_type: str,
        thumb: bytes | None = None,
    ) -> str:
        """Store a picture under the name the module docstring draws, of
        `file_type` and `number`, today, and return it; its thumbnail
        beside it when given."""
        subtype = media_type.partition("/")[2] or media_type
        name = self._add(file_type, number, data, _EXTENSIONS.get(media_type, subtype))
        if thumb is not None:
            thumb_path = self._dir / f"{_stem(name)}{_THUMB}"
            if not thumb_path.exists():
                self._write(thumb_path, thumb)
        return name

    def add_file(self, file_type: FileType, number: int, data: bytes, extension: str) -> str:
        """Store a raw file — bytes kept as they came — under the name the
        module docstring draws, marked `-orig`, `extension` its own, and
        return it."""
        return self._add(file_type, number, data, extension, mark=_ORIG)

    def get_picture(self, name: str) -> tuple[bytes, str] | None:
        """The picture's plain bytes and its media type, which its
        extension says. None for a raw file, when absent, or when the
        cipher cannot open it (a folder from another key) — served as
        absent, the way a sealed column that will not open reads as a
        sentinel rather than fail its caller."""
        media_type = _MEDIA_TYPES.get(Path(name).suffix.lower())
        if media_type is None or _stem(name).endswith(_ORIG):
            return None
        data = self.get_file(name)
        return (data, media_type) if data is not None else None

    def get_thumb(self, name: str) -> bytes | None:
        """The thumbnail's plain bytes, under `get_picture`'s rule."""
        return self._read(self._dir / f"{_stem(name)}{_THUMB}")

    def get_file(self, name: str) -> bytes | None:
        """Any file's plain bytes, a picture's or a raw one's, under
        `get_picture`'s rule."""
        return self._read(self._dir / name)

    def sweep(self, referenced: Iterable[str]) -> int:
        """Delete every file whose stem is not that of a name in
        `referenced`; how many went. A half-written temporary (a crash
        mid-write) goes with them: its name never matches."""
        if not self._dir.is_dir():
            return 0
        keep = {_stem(name) for name in referenced}
        gone = 0
        for path in self._dir.iterdir():
            if path.is_file() and _stem(path.name) not in keep:
                path.unlink()
                gone += 1
        return gone

    def _add(
        self, file_type: FileType, number: int, data: bytes, extension: str, mark: str = ""
    ) -> str:
        """Store `data` under its name, of `file_type` and `number`, and
        today, and return the name. A file already there is the same
        bytes and is left as it is."""
        day = datetime.now().astimezone().strftime("%Y%m%d")
        name = f"{file_type.value}-{number:04d}-{day}-{digest(data)}{mark}.{extension}"
        if not (self._dir / name).exists():
            self._write(self._dir / name, data)
        return name

    def _read(self, path: Path) -> bytes | None:
        try:
            sealed = path.read_bytes()
        except OSError:
            return None
        try:
            return self._cipher.unseal(sealed)
        except _DECRYPT_ERRORS:
            return None

    def _write(self, path: Path, data: bytes) -> None:
        """Sealed, then landed whole: written to a temporary beside the
        target and renamed over it, so a crash leaves no half file under
        a real name."""
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = self._dir / f".{secrets.token_hex(8)}.tmp"
        tmp.write_bytes(self._cipher.seal(data))
        os.replace(tmp, path)


def digest(data: bytes) -> str:
    """The digest a file of these bytes is named by."""
    return hashlib.blake2b(data, digest_size=_DIGEST_BYTES).hexdigest()


def digest_of(name: str) -> str:
    """The digest a stored file's name carries: the same bytes, the same
    digest, whoever owns the file."""
    return _stem(name).removesuffix(_ORIG).rsplit("-", 1)[-1]


def _stem(name: str) -> str:
    """The stem a file's name carries: the extension off, and the
    thumbnail's mark with it."""
    return name.removesuffix(_THUMB).rsplit(".", 1)[0]
