"""Minimal Google-search-style interactive boot terminal for TesseraOS."""

from __future__ import annotations

import json
import sys
from typing import Optional

from os_agent.auth import AgentSession, TokenAuthority
from os_agent.runtime import OSAgentRuntime


def render_banner(runtime: OSAgentRuntime, session: AgentSession) -> str:
    header = (
        f"TesseraOS Agent Terminal | image={runtime.image.name} "
        f"| profile={runtime.image.profile} | arch={runtime.board.arch}"
    )
    bar = "=" * max(len(header) + 4, 64)
    return (
        f"\n{bar}\n"
        f"  {header}\n"
        f"  peer={session.peer_id} | caps={','.join(sorted(session.caps))}\n"
        f"{bar}\n"
        "  Type a task or question (e.g. 'check system health', 'list drivers',\n"
        "  'build rtos', 'lockdown network'), 'auth <token>', or 'exit'.\n"
    )


def run_boot_terminal(
    runtime: OSAgentRuntime,
    authority: Optional[TokenAuthority] = None,
    initial_query: Optional[str] = None,
) -> int:
    """Launch the single-prompt OS Agent terminal or run a one-shot query."""
    session = runtime.local_operator_session()

    if initial_query is not None:
        receipt = runtime.execute_query(session, initial_query)
        print(json.dumps(receipt.to_dict(), indent=2))
        return 0 if receipt.ok else 1

    print(render_banner(runtime, session))
    while True:
        try:
            raw = input("[ Search / Ask Tessera Agent > ] ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nShutdown requested.")
            return 0

        if not raw:
            continue
        if raw.lower() in ("exit", "quit", "shutdown"):
            print("TesseraOS halting cleanly.")
            return 0

        if raw.startswith("auth ") and authority is not None:
            token = raw[5:].strip()
            verified = authority.verify(token)
            if verified is None:
                print("  [AUTH_FAILED] Invalid or expired capability token.")
            else:
                session = verified
                print(
                    f"  [AUTH_OK] Switched session to peer='{session.peer_id}' "
                    f"caps={sorted(session.caps)}"
                )
            continue

        receipt = runtime.execute_query(session, raw)
        status_tag = "OK" if receipt.ok else f"ERR:{receipt.error_code}"
        print(f"  [{status_tag}] ({receipt.intent} | {receipt.duration_ms}ms) {receipt.summary}")
        if receipt.data:
            print("  " + json.dumps(receipt.data, indent=2).replace("\n", "\n  "))
        sys.stdout.flush()
