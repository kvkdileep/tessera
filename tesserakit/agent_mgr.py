"""Agent Manager: install, verify, grant scoped OS API tokens, and rollback OS agents."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from os_agent.auth import TokenAuthority


@dataclass(frozen=True)
class AgentPackage:
    name: str
    version: str
    kind: str  # "subagent" | "plugin"
    description: str
    depends: List[str]
    requested_caps: List[str]
    exposed_apis: List[str]
    payload: str
    sha256: str
    sig: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def compute_agent_signature(name: str, version: str, sha256: str, secret: bytes) -> str:
    msg = f"agent:{name}@{version}:{sha256}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:32]


def load_agent_repo(
    repo_path: Path, root_dir: Path, signing_secret: bytes = b"tessera-agent-hub-key"
) -> Dict[str, AgentPackage]:
    data = json.loads(repo_path.read_text(encoding="utf-8"))
    entries: Dict[str, AgentPackage] = {}
    for item in data.get("agents", []):
        p_path = root_dir / item["payload"]
        digest = (
            hashlib.sha256(p_path.read_bytes()).hexdigest()
            if p_path.exists()
            else hashlib.sha256(item["name"].encode("utf-8")).hexdigest()
        )
        sig = item.get("sig") or compute_agent_signature(
            item["name"], item["version"], digest, signing_secret
        )
        entries[item["name"]] = AgentPackage(
            name=item["name"],
            version=item["version"],
            kind=item.get("kind", "subagent"),
            description=item.get("description", ""),
            depends=list(item.get("depends", [])),
            requested_caps=list(item.get("requested_caps", [])),
            exposed_apis=list(item.get("exposed_apis", [])),
            payload=item["payload"],
            sha256=item.get("sha256", digest),
            sig=sig,
        )
    return entries


class AgentManager:
    """Manages installable OS agents/plugins, capability token minting, and OS API bindings."""

    def __init__(
        self,
        repo_path: Path,
        state_dir: Path,
        root_dir: Path,
        authority: Optional[TokenAuthority] = None,
        signing_secret: bytes = b"tessera-agent-hub-key",
    ) -> None:
        self.repo_path = repo_path
        self.state_dir = state_dir
        self.root_dir = root_dir
        self.authority = authority if authority is not None else TokenAuthority()
        self.signing_secret = signing_secret
        self.repo = load_agent_repo(repo_path, root_dir, signing_secret)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "agents_installed.json"
        self.gen_path = self.state_dir / "agent_generations.json"
        if not self.db_path.exists():
            self._save_state({}, [])

    def _load_installed(self) -> Dict[str, Dict[str, object]]:
        return dict(json.loads(self.db_path.read_text(encoding="utf-8")))

    def _load_generations(self) -> List[Dict[str, object]]:
        if not self.gen_path.exists():
            return []
        return list(json.loads(self.gen_path.read_text(encoding="utf-8")))

    def _save_state(
        self, installed: Dict[str, Dict[str, object]], generations: List[Dict[str, object]]
    ) -> None:
        self.db_path.write_text(json.dumps(installed, indent=2), encoding="utf-8")
        self.gen_path.write_text(json.dumps(generations, indent=2), encoding="utf-8")

    def verify_signature(self, pkg: AgentPackage) -> bool:
        expected = compute_agent_signature(
            pkg.name, pkg.version, pkg.sha256, self.signing_secret
        )
        return hmac.compare_digest(pkg.sig, expected)

    def search(self, keyword: str = "") -> List[Dict[str, object]]:
        kw = keyword.strip().lower()
        return [
            self.repo[name].to_dict()
            for name in sorted(self.repo)
            if not kw
            or kw in name.lower()
            or kw in self.repo[name].description.lower()
        ]

    def install_agent(
        self,
        agent_name: str,
        approved_caps: Optional[Iterable[str]] = None,
        ttl_seconds: int = 3600,
    ) -> Dict[str, object]:
        """Verify, install an agent + deps, mint its scoped OS token, and register APIs."""
        if agent_name not in self.repo:
            return {"ok": False, "error": f"Agent '{agent_name}' not found in repository"}

        to_install: List[str] = []
        visiting: Set[str] = set()

        def _resolve(name: str) -> None:
            if name in to_install:
                return
            if name in visiting:
                raise ValueError(f"Agent dependency cycle at '{name}'")
            visiting.add(name)
            pkg = self.repo[name]
            if not self.verify_signature(pkg):
                raise PermissionError(f"Signature check failed for agent '{name}'")
            for dep in pkg.depends:
                _resolve(dep)
            visiting.remove(name)
            to_install.append(name)

        _resolve(agent_name)

        allowed_set = set(approved_caps) if approved_caps is not None else None
        for pname in to_install:
            pkg = self.repo[pname]
            if allowed_set is not None and not set(pkg.requested_caps).issubset(allowed_set):
                excess = sorted(set(pkg.requested_caps) - allowed_set)
                return {
                    "ok": False,
                    "error_code": "AGENT_CAP_ESCALATION_DENIED",
                    "error": f"Agent '{pname}' requested unapproved capabilities {excess}",
                }

        installed = self._load_installed()
        newly_installed: List[str] = []
        minted_tokens: Dict[str, str] = {}

        for pname in to_install:
            pkg = self.repo[pname]
            self.authority.unrevoke_peer(pkg.name)
            token = self.authority.mint(
                peer_id=pkg.name,
                caps=pkg.requested_caps,
                ttl_seconds=ttl_seconds,
            )
            minted_tokens[pname] = token
            if pname not in installed:
                newly_installed.append(pname)
            installed[pname] = {
                "name": pkg.name,
                "version": pkg.version,
                "kind": pkg.kind,
                "granted_caps": pkg.requested_caps,
                "exposed_apis": pkg.exposed_apis,
                "token": token,
            }

        generations = self._load_generations()
        gen_id = len(generations) + 1
        generations.append(
            {
                "generation": gen_id,
                "action": f"install_agent:{agent_name}",
                "agents": sorted(installed.keys()),
                "snapshot": installed,
            }
        )
        self._save_state(installed, generations)

        return {
            "ok": True,
            "generation": gen_id,
            "agent": agent_name,
            "newly_installed": newly_installed,
            "installed_agents": sorted(installed.keys()),
            "granted_caps": self.repo[agent_name].requested_caps,
            "exposed_apis": self.repo[agent_name].exposed_apis,
            "token": minted_tokens[agent_name],
            "all_tokens": minted_tokens,
        }

    def remove_agent(self, agent_name: str) -> Dict[str, object]:
        """Uninstall an agent and immediately revoke its OS API credentials."""
        installed = self._load_installed()
        if agent_name not in installed:
            return {"ok": False, "error": f"Agent '{agent_name}' is not installed"}
        old_tok = str(installed[agent_name].get("token", ""))
        if old_tok:
            self.authority.revoke_token(old_tok)
        self.authority.revoke_peer(agent_name)
        del installed[agent_name]

        generations = self._load_generations()
        gen_id = len(generations) + 1
        generations.append(
            {
                "generation": gen_id,
                "action": f"remove_agent:{agent_name}",
                "agents": sorted(installed.keys()),
                "snapshot": installed,
            }
        )
        self._save_state(installed, generations)
        return {
            "ok": True,
            "generation": gen_id,
            "removed": agent_name,
            "revoked": True,
            "installed_agents": sorted(installed.keys()),
        }

    def rollback(self, target_gen: Optional[int] = None) -> Dict[str, object]:
        """Atomically rollback installed agents and revoke credentials of removed agents."""
        generations = self._load_generations()
        if len(generations) < 2 and target_gen is None:
            return {"ok": False, "error": "No previous agent generation to rollback"}
        if target_gen is None:
            chosen = generations[-2]
        else:
            matches = [g for g in generations if g["generation"] == target_gen]
            if not matches:
                return {"ok": False, "error": f"Generation {target_gen} not found"}
            chosen = matches[0]

        current = self._load_installed()
        restored = dict(chosen["snapshot"])
        revoked_agents: List[str] = []
        for old_name, info in current.items():
            if old_name not in restored:
                tok = str(info.get("token", ""))
                if tok:
                    self.authority.revoke_token(tok)
                self.authority.revoke_peer(old_name)
                revoked_agents.append(old_name)

        new_gen_id = len(generations) + 1
        generations.append(
            {
                "generation": new_gen_id,
                "action": f"rollback:{chosen['generation']}",
                "agents": sorted(restored.keys()),
                "snapshot": restored,
            }
        )
        self._save_state(restored, generations)
        return {
            "ok": True,
            "rolled_back_to": chosen["generation"],
            "generation": new_gen_id,
            "revoked_agents": revoked_agents,
            "installed_agents": sorted(restored.keys()),
        }

    def list_installed(self) -> Dict[str, object]:
        installed = self._load_installed()
        sanitized = {
            k: {
                "name": v["name"],
                "version": v["version"],
                "kind": v["kind"],
                "granted_caps": v["granted_caps"],
                "exposed_apis": v["exposed_apis"],
            }
            for k, v in sorted(installed.items())
        }
        return {
            "count": len(sanitized),
            "agents": sanitized,
            "generations": [
                {"generation": g["generation"], "action": g["action"], "agents": g["agents"]}
                for g in self._load_generations()
            ],
        }
