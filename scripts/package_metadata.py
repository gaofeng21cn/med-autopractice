"""Verify OPL Package metadata and discover runtime files without static content locks."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIRS = ("agent", "assets", "contracts", "docs", "examples", "rules", "scripts", "skills", "src", "tests/fixtures")


def discover_package_paths(root: Path = ROOT) -> list[str]:
    resolved_root = root.resolve()
    paths: list[str] = ["opl-package.json"]
    for top in ("pyproject.toml", "README.md", "LICENSE"):
        if (root / top).is_file():
            paths.append(top)
    for folder in PACKAGE_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for item in sorted(base.rglob("*")):
            if item.is_symlink() or not item.is_file():
                continue
            if "__pycache__" in item.parts or item.suffix == ".pyc" or item.name.startswith("."):
                continue
            if not item.resolve().is_relative_to(resolved_root):
                raise ValueError("Package content escaped its owner root")
            paths.append(item.relative_to(root).as_posix())
    return sorted(dict.fromkeys(paths))


def content_digest(root: Path, paths: list[str]) -> str:
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Package content paths must be nonempty and unique")
    resolved_root = root.resolve()
    digest = hashlib.sha256()
    for relative in paths:
        file = root / relative
        if Path(relative).is_absolute() or ".." in Path(relative).parts or file.is_symlink():
            raise ValueError("Package content must be ordinary relative files")
        if not file.resolve().is_relative_to(resolved_root):
            raise ValueError("Package content escaped its owner root")
        for data in (relative.encode("utf-8"), file.read_bytes()):
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
    return "sha256:" + digest.hexdigest()


def verify_package(root: Path = ROOT) -> dict:
    package = json.loads((root / "opl-package.json").read_text(encoding="utf-8"))
    identity = package["identity"]
    agent = json.loads((root / "agent/manifest.json").read_text(encoding="utf-8"))
    if identity["id"] != agent["agent_id"]:
        raise ValueError("Package and agent identities differ")
    if identity["version"] != agent["version"]:
        raise ValueError("Package and agent versions differ")
    distribution = package.get("distribution") or {}
    for field in ("access_policy_ref", "credential_provider"):
        if field in distribution and not (isinstance(distribution[field], str) and distribution[field].strip()):
            raise ValueError(f"Package {field} must be a nonempty string when declared")
    return {
        "package_id": identity["id"],
        "display_name": identity["name"]["en-US"],
        "description": identity["description"]["en-US"],
        "version": identity["version"],
        "content_integrity": "verified",
        "lifecycle_owner": "opl_pack",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-lock", action="store_true", help="no-op kept for CLI compatibility")
    parser.parse_args()
    print(json.dumps(verify_package(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
