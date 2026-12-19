"""What a problem report may hold, and what it may not (DEC-107, DEC-079).

A report keeps versions, settings, counts and kinds of errors. It never keeps a picture's name, a folder path
or the Windows user name. scrub() removes all three from any text before the report is copied:

1. the user's folder, in every spelling (C:\\Users\\name, C:/Users/name, doubled backslashes), becomes %USERPROFILE%;
2. every other drive path, and whatever follows %USERPROFILE%, is cut to the end of its line or to the next quote;
3. every name given (a picture, a folder, the user's name) is removed wherever it still appears.
"""
from __future__ import annotations

import os
import re

USER_MARK = "%USERPROFILE%"
NAME_MARK = "<name removed>"
PATH_MARK = "<path removed>"

# A path starts at a drive letter or at the masked user folder. It runs to the end of its line or to the next
# quote, bracket or pipe, so a folder name with spaces, commas or non-English letters is cut whole.
_PATH = re.compile(r"(?:%USERPROFILE%|[A-Za-z]:[\\/])[^\"'<>|\r\n]*")


def scrub(text: str, names=(), user_folder: str | None = None, user_name: str | None = None) -> str:
    """Return text with the user's folder, every drive path and every given name taken out.

    user_folder and user_name default to this PC's USERPROFILE and USERNAME."""
    if user_folder is None:
        user_folder = os.environ.get("USERPROFILE", "")
    if user_name is None:
        user_name = os.environ.get("USERNAME", "")
    out = text
    if user_folder:
        spellings = {user_folder, user_folder.replace("\\", "/"), user_folder.replace("\\", "\\\\")}
        for s in sorted(spellings, key=len, reverse=True):
            out = re.sub(re.escape(s), USER_MARK, out, flags=re.IGNORECASE)
    out = _PATH.sub(lambda m: USER_MARK if m.group(0).startswith(USER_MARK) else PATH_MARK, out)
    for name in sorted({*names, user_name} - {""}, key=len, reverse=True):
        out = re.sub(re.escape(name), NAME_MARK, out, flags=re.IGNORECASE)
    return out
