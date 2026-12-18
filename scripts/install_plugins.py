"""Safe, reversible installer for NexusDesk DSH & Antigravity plugins.

Usage:
    python scripts/install_plugins.py --install
    python scripts/install_plugins.py --uninstall
    python scripts/install_plugins.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DSH_PLUGIN = PROJECT_ROOT / "plugins" / "dsh-nexus-hub"
SRC_AGY_PLUGIN = PROJECT_ROOT / "plugins" / "agy-nexus-hub"

DSH_HOME = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
DSH_PLUGIN_NAME = "dsh-nexus-hub"
DSH_PLUGIN_DEST = DSH_HOME / "plugins" / DSH_PLUGIN_NAME
DSH_PROFILE_DIR = Path(os.environ.get("DSH_PROFILE_DIR") or (DSH_HOME / "profiles" / "desktop"))
DSH_PROFILE_PKG = DSH_PROFILE_DIR / "package.json"
DSH_PROFILE_LINK = DSH_PROFILE_DIR / "node_modules" / DSH_PLUGIN_NAME

AGY_PLUGIN_DEST = Path.home() / ".gemini" / "config" / "plugins" / "nexus-hub"


def _copy_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)


def _create_junction(link_path: Path, target_path: Path) -> None:
    if link_path.exists() or link_path.is_symlink():
        if link_path.is_dir() and not link_path.is_symlink():
            # Remove existing directory/junction safely
            subprocess.run(["cmd", "/c", "rmdir", str(link_path)], check=False)
        else:
            link_path.unlink(missing_ok=True)
    link_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _remove_junction(link_path: Path) -> None:
    if link_path.exists() or link_path.is_symlink():
        res = subprocess.run(["cmd", "/c", "rmdir", str(link_path)], check=False)
        if res.returncode != 0 and link_path.exists():
            shutil.rmtree(link_path, ignore_errors=True)


def _resolve_node_command() -> str:
    sys_node = shutil.which("node")
    if sys_node:
        return sys_node
    bundled = (
        Path.home()
        / "AppData"
        / "Local"
        / "Programs"
        / "DeepSeek Harness"
        / "resources"
        / "runtime"
        / "primary-runtime"
        / "dependencies"
        / "node"
        / "bin"
        / "node.exe"
    )
    if bundled.exists():
        return str(bundled)
    return "node"


def install(dry_run: bool = False) -> None:
    print(f"[NexusDesk Installer] Project root: {PROJECT_ROOT}")

    # 1. Antigravity plugin
    print(f"1) Antigravity plugin -> {AGY_PLUGIN_DEST}")
    if not dry_run:
        _copy_tree(SRC_AGY_PLUGIN, AGY_PLUGIN_DEST)
        mcp_cfg_path = AGY_PLUGIN_DEST / "mcp_config.json"
        if mcp_cfg_path.exists():
            cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
            node_cmd = _resolve_node_command()
            if "mcpServers" in cfg and "nexus-hub" in cfg["mcpServers"]:
                cfg["mcpServers"]["nexus-hub"]["command"] = node_cmd
                mcp_cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("   [OK] Installed Antigravity plugin (nexus-hub)")

    # 2. DSH plugin copy
    print(f"2) DSH plugin files   -> {DSH_PLUGIN_DEST}")
    if not dry_run:
        _copy_tree(SRC_DSH_PLUGIN, DSH_PLUGIN_DEST)
        print("   [OK] Copied dsh-nexus-hub plugin")

    # 3. Register into DSH desktop profile package.json (with first-time backup)
    print(f"3) DSH profile config -> {DSH_PROFILE_PKG}")
    if not DSH_PROFILE_PKG.exists():
        print(f"   [WARN] DSH profile package.json not found at {DSH_PROFILE_PKG}; skipping DSH registration.")
        return

    raw = DSH_PROFILE_PKG.read_text(encoding="utf-8")
    pkg = json.loads(raw)
    backup = DSH_PROFILE_PKG.with_name("package.json.bak-before-nexus-hub")

    if not dry_run:
        if not backup.exists():
            backup.write_text(raw, encoding="utf-8")
            print(f"   [OK] Backed up original package.json -> {backup.name}")

        pkg.setdefault("dependencies", {})[DSH_PLUGIN_NAME] = f"link:{DSH_PLUGIN_DEST.as_posix()}"
        bundles = pkg.setdefault("dsh", {}).setdefault("profile", {}).setdefault("bundles", [])
        if DSH_PLUGIN_NAME not in bundles:
            bundles.append(DSH_PLUGIN_NAME)
        DSH_PROFILE_PKG.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("   [OK] Registered dsh-nexus-hub in DSH desktop profile")

        _create_junction(DSH_PROFILE_LINK, DSH_PLUGIN_DEST)
        print(f"   [OK] Created junction {DSH_PROFILE_LINK} -> {DSH_PLUGIN_DEST}")
    else:
        print("   [DRY-RUN] Would update package.json and create junction.")

    print("\nDone! Restart DeepSeek Harness (and reload Antigravity plugins if needed) to activate.")


def uninstall(dry_run: bool = False) -> None:
    print("[NexusDesk Uninstaller]")
    if not dry_run:
        if AGY_PLUGIN_DEST.exists():
            shutil.rmtree(AGY_PLUGIN_DEST)
            print(f"   [OK] Removed {AGY_PLUGIN_DEST}")
        if DSH_PROFILE_PKG.exists():
            pkg = json.loads(DSH_PROFILE_PKG.read_text(encoding="utf-8"))
            pkg.get("dependencies", {}).pop(DSH_PLUGIN_NAME, None)
            bundles = pkg.get("dsh", {}).get("profile", {}).get("bundles", [])
            if DSH_PLUGIN_NAME in bundles:
                bundles.remove(DSH_PLUGIN_NAME)
            DSH_PROFILE_PKG.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"   [OK] Unregistered {DSH_PLUGIN_NAME} from {DSH_PROFILE_PKG}")
        _remove_junction(DSH_PROFILE_LINK)
        if DSH_PLUGIN_DEST.exists():
            shutil.rmtree(DSH_PLUGIN_DEST)
            print(f"   [OK] Removed {DSH_PLUGIN_DEST}")
    else:
        print("   [DRY-RUN] Would remove both plugins and junction.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Install or uninstall NexusDesk DSH & Antigravity plugins")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--uninstall", action="store_true")
    group.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.uninstall:
        uninstall(dry_run=False)
    elif args.dry_run:
        install(dry_run=True)
    else:
        install(dry_run=False)


if __name__ == "__main__":
    main()
