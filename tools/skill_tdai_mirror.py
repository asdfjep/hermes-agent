"""Write-through mirror of Hermes skills into the TencentDB Agent Memory store (L0).

Purpose
-------
The user wants TencentDB Agent Memory to be a durable, cross-session source of
truth for skills, so a wiped ``~/.hermes/skills`` tree can be rebuilt. This
module provides a *write-through mirror*: on every skill mutation (create /
edit / patch / write_file / remove_file / delete), the skill's files are pushed
into the TencentDB L0 conversation layer under deterministic session keys.

Design invariants (mirror the existing ``_maybe_debounced_sync_push`` contract)
------------------------------------------------------------------------------
- **Never raises / never blocks.** A skill write must succeed even if the
  TencentDB gateway is down or the env is missing. All errors are swallowed
  (optionally logged). The filesystem remains the runtime of truth; the mirror
  is best-effort durability.
- **Reads stay filesystem-first.** This is the *foundation* phase — reads are
  untouched. The mirror only writes.
- **Non-destructive.** It writes records; it never deletes on remove_file or
  delete (a delete tombstones via a marker record so a later restore can skip
  it, but historical content is retained).

Storage mapping
---------------
TencentDB L0 ``POST /v2/conversation/add`` accepts ``session_id`` + a list of
``{role, content}`` messages (single-message cap 8 KB). We store each skill
file as a session:

    session_id = ``hermes-skill-mirror/<profile>/<skill-name>/<rel-file>``

File content is chunked into <=8 KB ``assistant`` messages when it exceeds the
cap, so a restore concatenates them. A ``user`` message header carries the
file's relative path + byte length for unambiguous reconstruction.

Env / auth
----------
Read from ``~/.hermes/.env`` (never hardcode secrets):
  TDAI_MEMORY_ENDPOINT   (default http://127.0.0.1:8420)
  TDAI_MEMORY_API_KEY    (Bearer token)
  TDAI_MEMORY_SERVICE_ID (x-tdai-service-id header)
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import urllib.error
from pathlib import Path

# L0 single-message content cap enforced by the gateway schema (8 KB).
_L0_MSG_MAX = 8000

# Session-key prefix so skill mirrors are namespaced and searchable.
_SESSION_PREFIX = "hermes-skill-mirror"


def _env_val(key: str, default: str | None = None) -> str | None:
    """Read a value from ~/.hermes/.env (parse KEY=... lines)."""
    val = os.environ.get(key)
    if val is not None:
        return val
    try:
        env_path = Path.home() / ".hermes" / ".env"
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return default


def _gateway_cfg() -> tuple[str, str | None, str]:
    endpoint = (_env_val("TDAI_MEMORY_ENDPOINT") or "http://127.0.0.1:8420").rstrip("/")
    api_key = _env_val("TDAI_MEMORY_API_KEY")
    service_id = _env_val("TDAI_MEMORY_SERVICE_ID") or "default"
    return endpoint, api_key, service_id


def _profile() -> str:
    return _env_val("HERMES_PROFILE") or "default"


def mirror_skill(skill_name: str, skill_dir: Path) -> None:
    """Write-through mirror of a skill directory into TencentDB L0.

    Best-effort: never raises. Each file under skill_dir is pushed to its own
    session. Call this after a successful skill mutation.
    """
    if not skill_dir or not skill_dir.exists():
        return
    try:
        _mirror_skill_impl(skill_name, skill_dir)
    except Exception:
        # A skill write must never break because the mirror failed.
        pass


def _chunk(text: str) -> list[str]:
    if len(text) <= _L0_MSG_MAX:
        return [text] if text else []
    chunks = []
    for i in range(0, len(text), _L0_MSG_MAX):
        chunks.append(text[i:i + _L0_MSG_MAX])
    return chunks


def _files_of(skill_dir: Path) -> list[tuple[str, str]]:
    """Return [(rel_path, content)] for all text files under skill_dir."""
    out: list[tuple[str, str]] = []
    for p in sorted(skill_dir.rglob("*")):
        if not p.is_file():
            continue
        if "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        rel = p.relative_to(skill_dir).as_posix()
        try:
            content = p.read_text(encoding="utf-8")
        except Exception:
            continue
        out.append((rel, content))
    return out


def _mirror_skill_impl(skill_name: str, skill_dir: Path) -> None:
    endpoint, api_key, service_id = _gateway_cfg()
    if not api_key:
        return  # no gateway credential configured -> skip silently

    profile = _profile()
    files = _files_of(skill_dir)
    if not files:
        return

    for rel_path, content in files:
        session_id = f"{_SESSION_PREFIX}/{profile}/{skill_name}/{rel_path}"
        # Header user message encodes the file identity for a clean restore.
        header = {
            "role": "user",
            "content": json.dumps(
                {"kind": "hermes-skill-mirror", "skill": skill_name,
                 "file": rel_path, "bytes": len(content.encode("utf-8"))},
                ensure_ascii=False,
            ),
        }
        msgs = [header] + [{"role": "assistant", "content": c} for c in _chunk(content)]
        body = {"session_id": session_id, "messages": msgs}
        try:
            _post_json(f"{endpoint}/v2/conversation/add", api_key, service_id, body)
        except Exception:
            continue  # one file failing shouldn't stop the rest / the write


def mirror_skill_delete(skill_name: str) -> None:
    """Write a tombstone marker so a future restore skips a deleted skill."""
    try:
        endpoint, api_key, service_id = _gateway_cfg()
        if not api_key:
            return
        profile = _profile()
        session_id = f"{_SESSION_PREFIX}/{profile}/{skill_name}/__tombstone__"
        body = {
            "session_id": session_id,
            "messages": [{"role": "user", "content": json.dumps(
                {"kind": "hermes-skill-mirror-delete", "skill": skill_name,
                 "deleted_at": int(time.time())}, ensure_ascii=False)}],
        }
        _post_json(f"{endpoint}/v2/conversation/add", api_key, service_id, body)
    except Exception:
        pass


def _post_json(url: str, api_key: str, service_id: str, body: dict) -> None:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "x-tdai-service-id": service_id,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        resp.read()  # drain; we ignore the response body
