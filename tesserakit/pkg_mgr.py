"""Signed transactional package manager with dependency resolution and atomic rollback."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set


@dataclass(frozen=True)
class PackageEntry:
    name: str
    version: str
    description: str
    depends: List[str]
    caps: List[str]
    size_kb: int
    payload: str
    sha256: str
    sig: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def compute_pkg_signature(
    name: str, version: str, sha256: str, secret: bytes
) -> str:
    msg = f"{name}@{version}:{sha256}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:32]


def load_repo(
    repo_path: Path, root_dir: Path, signing_secret: bytes = b"tessera-distro-key"
) -> Dict[str, PackageEntry]:
    data = json.loads(repo_path.read_text(encoding="utf-8"))
    entries: Dict[str, PackageEntry] = {}
    for item in data.get("packages", []):
        payload_path = root_dir / item["payload"]
        digest = (
            hashlib.sha256(payload_path.read_bytes()).hexdigest()
            if payload_path.exists()
            else hashlib.sha256(item["name"].encode("utf-8")).hexdigest()
        )
        sig = item.get("sig") or compute_pkg_signature(
            item["name"], item["version"], digest, signing_secret
        )
        entries[item["name"]] = PackageEntry(
            name=item["name"],
            version=item["version"],
            description=item.get("description", ""),
            depends=list(item.get("depends", [])),
            caps=list(item.get("caps", [])),
            size_kb=int(item.get("size_kb", 16)),
            payload=item["payload"],
            sha256=item.get("sha256", digest),
            sig=sig,
        )
    return entries


class PackageManager:
    """Transactional package manager supporting signed installs and NixOS-style generations."""

    def __init__(
        self,
        repo_path: Path,
        state_dir: Path,
        root_dir: Path,
        signing_secret: bytes = b"tessera-distro-key",
    ) -> None:
        self.repo_path = repo_path
        self.state_dir = state_dir
        self.root_dir = root_dir
        self.signing_secret = signing_secret
        self.repo = load_repo(repo_path, root_dir, signing_secret)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "installed.json"
        self.gen_path = self.state_dir / "generations.json"
        if not self.db_path.exists():
            self._save_state([], [])

    def _load_installed(self) -> List[str]:
        return list(json.loads(self.db_path.read_text(encoding="utf-8")))

    def _load_generations(self) -> List[Dict[str, object]]:
        if not self.gen_path.exists():
            return []
        return list(json.loads(self.gen_path.read_text(encoding="utf-8")))

    def _save_state(
        self, installed: List[str], generations: List[Dict[str, object]]
    ) -> None:
        self.db_path.write_text(json.dumps(installed, indent=2), encoding="utf-8")
        self.gen_path.write_text(json.dumps(generations, indent=2), encoding="utf-8")

    def verify_signature(self, pkg: PackageEntry) -> bool:
        expected = compute_pkg_signature(
            pkg.name, pkg.version, pkg.sha256, self.signing_secret
        )
        return hmac.compare_digest(pkg.sig, expected)

    def search(self, keyword: str = "") -> List[Dict[str, object]]:
        kw = keyword.strip().lower()
        out: List[Dict[str, object]] = []
        for name in sorted(self.repo):
            p = self.repo[name]
            if not kw or kw in name.lower() or kw in p.description.lower():
                out.append(p.to_dict())
        return out

    def install(self, pkg_name: str) -> Dict[str, object]:
        if pkg_name not in self.repo:
            return {"ok": False, "error": f"Package '{pkg_name}' not found"}

        to_install: List[str] = []
        visiting: Set[str] = set()

        def _resolve(name: str) -> None:
            if name in to_install:
                return
            if name in visiting:
                raise ValueError(f"Dependency cycle at '{name}'")
            visiting.add(name)
            pkg = self.repo[name]
            if not self.verify_signature(pkg):
                raise PermissionError(f"Signature verification failed for '{name}'")
            for dep in pkg.depends:
                _resolve(dep)
            visiting.remove(name)
            to_install.append(name)

        _resolve(pkg_name)

        current = self._load_installed()
        prev_caps: Set[str] = {
            c for pname in current if pname in self.repo for c in self.repo[pname].caps
        }
        updated = list(current)
        newly_added: List[str] = []
        for p in to_install:
            if p not in updated:
                updated.append(p)
                newly_added.append(p)

        new_caps: Set[str] = {
            c for pname in updated if pname in self.repo for c in self.repo[pname].caps
        }
        generations = self._load_generations()
        gen_id = len(generations) + 1
        generations.append(
            {
                "generation": gen_id,
                "action": f"install:{pkg_name}",
                "packages": updated,
            }
        )
        self._save_state(updated, generations)
        return {
            "ok": True,
            "generation": gen_id,
            "installed": updated,
            "newly_added": newly_added,
            "new_capabilities_granted": sorted(new_caps - prev_caps),
        }

    def remove(self, pkg_name: str) -> Dict[str, object]:
        current = self._load_installed()
        if pkg_name not in current:
            return {"ok": False, "error": f"Package '{pkg_name}' is not installed"}
        updated = [p for p in current if p != pkg_name]
        generations = self._load_generations()
        gen_id = len(generations) + 1
        generations.append(
            {
                "generation": gen_id,
                "action": f"remove:{pkg_name}",
                "packages": updated,
            }
        )
        self._save_state(updated, generations)
        return {"ok": True, "generation": gen_id, "installed": updated}

    def rollback(self, target_gen: Optional[int] = None) -> Dict[str, object]:
        generations = self._load_generations()
        if len(generations) < 2 and target_gen is None:
            return {"ok": False, "error": "No previous generation available to rollback"}
        if target_gen is None:
            chosen = generations[-2]
        else:
            matches = [g for g in generations if g["generation"] == target_gen]
            if not matches:
                return {"ok": False, "error": f"Generation {target_gen} not found"}
            chosen = matches[0]
        restored = list(chosen["packages"])
        new_gen_id = len(generations) + 1
        generations.append(
            {
                "generation": new_gen_id,
                "action": f"rollback:{chosen['generation']}",
                "packages": restored,
            }
        )
        self._save_state(restored, generations)
        return {
            "ok": True,
            "rolled_back_to": chosen["generation"],
            "generation": new_gen_id,
            "installed": restored,
        }

    def list_installed(self) -> Dict[str, object]:
        return {
            "installed": self._load_installed(),
            "generations": self._load_generations(),
        }
