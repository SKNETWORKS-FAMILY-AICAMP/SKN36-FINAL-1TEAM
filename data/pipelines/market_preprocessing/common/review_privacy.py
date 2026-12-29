"""No network calls. Text only leaves memory through an explicitly restricted writer."""

import csv
import html
import io
import json
import os
import re
import subprocess
import unicodedata
from pathlib import Path

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")
HANDLE = re.compile(r"(?<!\w)@[\w.]{3,}")


def clean_text(value):
    content = html.unescape(str(value or ""))
    content = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", content, flags=re.I | re.S)
    # Only real tags: "<3" and "a < b" are review content.
    content = re.sub(r"</?[A-Za-z][^<>]*>", " ", content)
    content = unicodedata.normalize("NFC", content)
    content = " ".join(content.split())
    flags = []
    for label, pattern in [("email", EMAIL), ("phone_or_long_numeric", PHONE), ("handle", HANDLE)]:
        if pattern.search(content):
            flags.append(label)
            content = pattern.sub("[REDACTED]", content)
    return content, flags


def script_hint(content):
    # Script families are observable; they are not verified language labels.
    ranges = {
        "hangul": r"[가-힣]",
        "kana": r"[ぁ-ヿ]",
        "han": r"[一-鿿]",
        "thai": r"[ก-๛]",
        "arabic": r"[\u0600-\u06ff]",
        "cyrillic": r"[А-я]",
        "latin": r"[A-Za-z]",
    }
    return [label for label, pattern in ranges.items() if re.search(pattern, content)]


def restricted_folder(path: Path):
    path.mkdir(exist_ok=False)
    if os.name == "nt":
        who = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True, text=True
        )
        identity = next(csv.reader(io.StringIO(who.stdout.strip())))[1]
        command = ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{identity}:(OI)(CI)F"]
        subprocess.run(command, check=True, capture_output=True)
        # A parent made with mode 0o700 hands these down as explicit entries: owner, SYSTEM, admins.
        groups = ["*S-1-3-4", "*S-1-5-18", "*S-1-5-32-544"]
        subprocess.run(["icacls", str(path), "/remove:g", *groups], check=True, capture_output=True)
        # Independently inspect the actual resulting DACL without exposing the account name.
        escaped = str(path).replace("'", "''")
        query = (
            "$ErrorActionPreference='Stop'; "
            f"$a=([System.IO.DirectoryInfo]::new('{escaped}')).GetAccessControl(); "
            "$ids=@($a.Access | ForEach-Object {"
            "$_.IdentityReference.Translate("
            "[System.Security.Principal.SecurityIdentifier]).Value}); "
            "@{protected=$a.AreAccessRulesProtected;ids=$ids}|ConvertTo-Json -Compress"
        )
        actual = subprocess.run(
            ["powershell", "-NoProfile", "-Command", query],
            check=True,
            capture_output=True,
            text=True,
        )
        acl = json.loads(actual.stdout)
        if not acl["protected"] or set(acl["ids"]) != {identity}:
            raise PermissionError("Owner-only ACL verification failed")
    else:
        path.chmod(0o700)
        if path.stat().st_mode & 0o077:
            raise PermissionError("Owner-only directory verification failed")
    return {"owner_only_access_verified": True, "owner_name_exported": False}


def write_internal(run, rows):
    from .provenance import sha256

    folder = run.output / "restricted"
    policy = restricted_folder(folder)
    path = folder / "reviews_cleaned.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        for row in sorted(rows, key=lambda r: r["review_key"]):
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    if os.name != "nt":
        path.chmod(0o600)
    return {
        **policy,
        "file": "restricted/reviews_cleaned.jsonl",
        "rows": len(rows),
        "sha256": sha256(path),
        "purpose": "internal analysis only; not public/service response",
    }
