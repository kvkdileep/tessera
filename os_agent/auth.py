"""Capability-scoped HMAC token authority with attenuation and revocation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import FrozenSet, Iterable, Optional, Set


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
        "ocp.mctp",
        "ocp.pldm",
        "ocp.redfish",
        "ocp.spdm",
        "ocp.fpga",
        "ocp.ltpi",
        "ocp.i3c",
        "ocp.ras",
    }
)


@dataclass(frozen=True)
class AgentSession:
    peer_id: str
    caps: FrozenSet[str]
    authenticated: bool
    local_console: bool = False
    expires_at: float = 0.0
    token_id: str = ""

    def has_caps(self, required: Iterable[str]) -> bool:
        if "*" in self.caps:
            return True
        return set(required).issubset(self.caps)


class TokenAuthority:
    """Issues, attenuates, revokes, and verifies HMAC-SHA256 capability tokens."""

    def __init__(self, secret: Optional[bytes] = None) -> None:
        self._secret = secret if secret is not None else secrets.token_bytes(32)
        self._revoked_tokens: Set[str] = set()
        self._revoked_peers: Set[str] = set()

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

    def attenuate(
        self,
        parent_token: str,
        sub_peer: str,
        subset_caps: Iterable[str],
        ttl_seconds: int = 900,
    ) -> Optional[str]:
        """Delegate a strictly narrower, shorter-lived capability token to a sub-agent."""
        parent = self.verify(parent_token)
        if parent is None:
            return None
        requested = set(c.strip() for c in subset_caps if c.strip())
        if not requested:
            return None
        if "*" not in parent.caps and not requested.issubset(parent.caps):
            return None
        remaining = max(1, int(parent.expires_at - time.time()))
        bounded_ttl = min(ttl_seconds, remaining)
        return self.mint(peer_id=sub_peer, caps=requested, ttl_seconds=bounded_ttl)

    def revoke_token(self, token: str) -> None:
        parts = token.strip().split(".")
        if len(parts) == 3:
            self._revoked_tokens.add(parts[2])

    def revoke_peer(self, peer_id: str) -> None:
        self._revoked_peers.add(peer_id.strip())

    def unrevoke_peer(self, peer_id: str) -> None:
        self._revoked_peers.discard(peer_id.strip())

    def verify(self, token: str, now: Optional[float] = None) -> Optional[AgentSession]:
        parts = token.strip().split(".")
        if len(parts) != 3 or parts[0] != "tess1":
            return None
        _, encoded, sig = parts
        if sig in self._revoked_tokens:
            return None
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
        if peer_id in self._revoked_peers:
            return None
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
            token_id=sig,
        )


def mint_token(
    authority: TokenAuthority, peer_id: str, caps: Iterable[str], ttl_seconds: int = 3600
) -> str:
    return authority.mint(peer_id=peer_id, caps=caps, ttl_seconds=ttl_seconds)


def verify_token(authority: TokenAuthority, token: str) -> Optional[AgentSession]:
    return authority.verify(token)
