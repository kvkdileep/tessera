"""Capability-scoped HMAC token authority for external agents talking to Tessera OS Agent."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import FrozenSet, Iterable, Optional


ALL_AGENT_CAPS: FrozenSet[str] = frozenset(
    {
        "sys.inspect",
        "drv.list",
        "drv.build",
        "net.status",
        "net.policy",
        "disk.inspect",
        "telemetry.analyze",
        "sys.power",
    }
)


@dataclass(frozen=True)
class AgentSession:
    peer_id: str
    caps: FrozenSet[str]
    authenticated: bool
    local_console: bool = False
    expires_at: float = 0.0

    def has_caps(self, required: Iterable[str]) -> bool:
        if "*" in self.caps:
            return True
        return set(required).issubset(self.caps)


class TokenAuthority:
    """Issues and verifies HMAC-SHA256 capability tokens with zero ambient authority."""

    def __init__(self, secret: Optional[bytes] = None) -> None:
        self._secret = secret if secret is not None else secrets.token_bytes(32)

    def mint(
        self, peer_id: str, caps: Iterable[str], ttl_seconds: int = 3600
    ) -> str:
        clean_peer = peer_id.strip()
        if not clean_peer or ":" in clean_peer or "|" in clean_peer:
            raise ValueError("peer_id must be non-empty and cannot contain ':' or '|'")
        cap_list = sorted(set(c.strip() for c in caps if c.strip()))
        if not cap_list:
            raise ValueError("At least one capability must be granted")
        exp = int(time.time()) + ttl_seconds
        raw_payload = f"{clean_peer}|{','.join(cap_list)}|{exp}".encode("utf-8")
        encoded = base64.urlsafe_b64encode(raw_payload).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()[:32]
        return f"tess1.{encoded}.{sig}"

    def verify(self, token: str, now: Optional[float] = None) -> Optional[AgentSession]:
        parts = token.strip().split(".")
        if len(parts) != 3 or parts[0] != "tess1":
            return None
        _, encoded, sig = parts
        expected = hmac.new(
            self._secret, encoded.encode("ascii"), hashlib.sha256
        ).hexdigest()[:32]
        if not hmac.compare_digest(sig, expected):
            return None
        padded = encoded + "=" * (-len(encoded) % 4)
        try:
            payload = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        except Exception:
            return None
        fields = payload.split("|")
        if len(fields) != 3:
            return None
        peer_id, caps_csv, exp_str = fields
        if not exp_str.isdigit():
            return None
        exp = int(exp_str)
        current = time.time() if now is None else now
        if current > exp:
            return None
        caps = frozenset(c for c in caps_csv.split(",") if c)
        return AgentSession(
            peer_id=peer_id,
            caps=caps,
            authenticated=True,
            local_console=False,
            expires_at=float(exp),
        )


def mint_token(
    authority: TokenAuthority, peer_id: str, caps: Iterable[str], ttl_seconds: int = 3600
) -> str:
    return authority.mint(peer_id=peer_id, caps=caps, ttl_seconds=ttl_seconds)


def verify_token(authority: TokenAuthority, token: str) -> Optional[AgentSession]:
    return authority.verify(token)
