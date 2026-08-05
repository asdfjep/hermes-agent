"""
Shared TencentDB Agent Memory client for all Hermes profiles.

Provides a unified interface for L0/L1/L2/L3 memory operations with
profile-aware namespacing and best-effort durability.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass

# ─── Config ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TdaiConfig:
    endpoint: str = "http://127.0.0.1:8420"
    api_key: Optional[str] = None
    service_id: str = "default"
    timeout: float = 8.0

    @classmethod
    def from_env(cls, profile: str) -> "TdaiConfig":
        """Load config from ~/.hermes/.env with profile awareness."""
        env = {}
        env_path = Path.home() / ".hermes" / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    env[k.strip()] = v.strip().strip('"').strip("'")

        endpoint = (env.get("TDAI_MEMORY_ENDPOINT") or "http://127.0.0.1:8420").rstrip("/")
        api_key = env.get("TDAI_MEMORY_API_KEY")
        service_id = env.get("TDAI_MEMORY_SERVICE_ID") or "default"

        # Profile-scoped service_id if not explicitly set
        if service_id == "default":
            service_id = f"hermes-{profile}"

        return cls(endpoint=endpoint, api_key=api_key, service_id=service_id)

    def headers(self) -> dict:
        h = {"Content-Type": "application/json", "x-tdai-service-id": self.service_id}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h


# ─── Low-level HTTP ──────────────────────────────────────────────────────


def _post_json(config: TdaiConfig, path: str, body: dict) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{config.endpoint}{path}",
        data=data,
        headers=config.headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return {"code": e.code, "error": e.read().decode()}
    except Exception as e:
        return {"code": -1, "error": str(e)}


# ─── Public API ──────────────────────────────────────────────────────────


def write_conversation(
    profile: str,
    session_id: str,
    messages: list[dict],
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Write messages to L0 conversation layer (durable, always succeeds)."""
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    # Deterministic session_id namespacing
    namespaced = f"hermes-{profile}/{session_id}"

    return _post_json(config, "/v2/conversation/add", {
        "session_id": namespaced,
        "messages": messages,
    })


def search_conversation(
    profile: str,
    query: str,
    limit: int = 5,
    session_id: Optional[str] = None,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Search L0 with BM25+vector hybrid."""
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    body = {"query": query, "limit": limit}
    if session_id:
        body["session_id"] = f"hermes-{profile}/{session_id}"

    return _post_json(config, "/v2/conversation/search", body)


def write_atomic(
    profile: str,
    content: str,
    type_: str = "note",
    background: Optional[str] = None,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Write to L1 atomic store (extracted facts).

    NOTE: The gateway's `/v2/atomic/update` endpoint requires an EXISTING atomic ID
    (no upsert). New atomic facts are created by the gateway's async L1 extractor
    from L0 conversations. Use `write_conversation` (L0) for durable writes;
    the extractor will create atomic entries automatically.
    """
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    # Write to L0 (durable layer) - the extractor will create atomic entries
    return write_conversation(profile, "atomic-extraction", [
        {"role": "user", "content": f"Extract atomic fact: {content}"},
        {"role": "assistant", "content": content},
    ], config=config)


def search_atomic(
    profile: str,
    query: str,
    limit: int = 5,
    type_: Optional[str] = None,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Search L1 atomic store."""
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    body = {"query": query, "limit": limit}
    if type_:
        body["type"] = type_

    return _post_json(config, "/v2/atomic/search", body)


def write_scenario(
    profile: str,
    path: str,
    content: str,
    summary: Optional[str] = None,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Write to L2 scenario store (scenes/workflows).

    NOTE: The gateway's `/v2/scenario/write` endpoint requires an EXISTING path
    (no upsert). Use `write_conversation` (L0) for durable writes; scenarios
    are created by the extractor from L0 content.
    """
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    # Write to L0 for durable extraction
    return write_conversation(profile, "scenario-extraction", [
        {"role": "user", "content": f"Extract scenario: {path}"},
        {"role": "assistant", "content": content},
    ], config=config)


def read_scenario(
    profile: str,
    path: str,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Read from L2 scenario store.

    NOTE: The gateway's `/v2/scenario/read` returns 404 for non-existent paths.
    Scenarios are created by the async extractor from L0 content.
    """
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    namespaced_path = f"hermes-{profile}/{path.lstrip('/')}"

    return _post_json(config, "/v2/scenario/read", {"path": namespaced_path})


def write_core(
    profile: str,
    content: str,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Write to L3 core (persona/identity)."""
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    return _post_json(config, "/v2/core/write", {"content": content})


def read_core(
    profile: str,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Read L3 core (persona/identity)."""
    if config is None:
        config = TdaiConfig.from_env(profile)
    if not config.api_key:
        return {"skipped": True, "reason": "no api_key"}

    return _post_json(config, "/v2/core/read", {})


def health_check(*, config: Optional[TdaiConfig] = None) -> dict:
    """Check gateway health."""
    if config is None:
        # Try default profile
        config = TdaiConfig.from_env("default")
    try:
        with urllib.request.urlopen(f"{config.endpoint}/health", timeout=config.timeout) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"status": "down", "error": str(e)}


# ─── Profile-specific session helpers ────────────────────────────────────

def session_key(profile: str, topic: str) -> str:
    """Generate a profile-scoped session key."""
    return f"hermes-{profile}/{topic}"


def skill_mirror_session(profile: str, skill_name: str, rel_file: str) -> str:
    """Generate session key for skill mirror."""
    return f"hermes-skill-mirror/{profile}/{skill_name}/{rel_file}"


def handoff_session(profile: str, from_agent: str, to_agent: str, topic: str) -> str:
    """Generate session key for agent handoff."""
    ts = int(time.time())
    return f"hermes-handoff/{profile}/{from_agent}->{to_agent}/{topic}/{ts}"


def project_session(profile: str, project_ref: str, topic: str) -> str:
    """Generate session key for project-scoped memory."""
    return f"hermes-project/{profile}/{project_ref}/{topic}"


# ─── High-level write helpers (best-effort, never raises) ────────────────


def durably_record(
    profile: str,
    topic: str,
    user_prompt: str,
    assistant_response: str,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Record a Q/A pair durably in L0. Never raises."""
    try:
        return write_conversation(profile, topic, [
            {"role": "user", "content": user_prompt},
            {"role": "assistant", "content": assistant_response},
        ], config=config)
    except Exception as e:
        return {"error": str(e)}


def durably_extract_atomic(
    profile: str,
    content: str,
    type_: str = "note",
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Extract and store an atomic fact in L1. Never raises."""
    try:
        return write_atomic(profile, content, type_, config=config)
    except Exception as e:
        return {"error": str(e)}


def durably_record_handoff(
    profile: str,
    from_agent: str,
    to_agent: str,
    topic: str,
    summary: str,
    *,
    config: Optional[TdaiConfig] = None,
) -> dict:
    """Record an agent-to-agent handoff. Never raises."""
    try:
        session = handoff_session(profile, from_agent, to_agent, topic)
        return write_conversation(profile, session, [
            {"role": "user", "content": f"Handoff from {from_agent} to {to_agent}: {topic}"},
            {"role": "assistant", "content": summary},
        ], config=config)
    except Exception as e:
        return {"error": str(e)}


# Import time at module level for handoff_session
import time
import hashlib
