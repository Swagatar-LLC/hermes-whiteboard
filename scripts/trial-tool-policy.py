"""Resolve and verify the trial policy with the installed host's selection logic.

Run with the host Python (HERMES_PYTHON for trial-install.sh). Bind the launcher source,
register tools without lazy installs, and extract model_tools' pure selectors.
Print the verified disabled_toolsets JSON for `hermes config set`.
"""
import ast
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Optional

WEB = {"web_search", "web_extract"}


def host_selection():
    launcher = Path(shutil.which("hermes") or "").resolve()
    host = Path(os.environ.get("HERMES_SOURCE", launcher.parent.parent.parent)).resolve()
    if not (host / "model_tools.py").is_file() or (host / ".hermes/bin/hermes").resolve() != launcher:
        raise RuntimeError("Cannot bind selector source to hermes launcher; set HERMES_SOURCE to its checkout")
    sys.path.insert(0, str(host))
    import toolsets
    from tools.registry import discover_builtin_tools, registry

    if Path(toolsets.__file__).resolve() != host / "toolsets.py":
        raise RuntimeError("Wrong host toolsets module; refusing trial install")
    # Registration must include dynamic groups. Never provision dependencies while probing.
    os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
    discover_builtin_tools()
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    discover_plugins()
    if os.environ.get("WHITEBOARD_TRIAL_DISCOVER") == "1":
        manager = get_plugin_manager()
        manifests = [m for m in manager._collect_directory_manifests() if m.name == "whiteboard"]
        if len(manifests) != 1:
            raise RuntimeError("Installed whiteboard manifest missing or ambiguous")
        manager._load_plugin(manifests[0])
        if not toolsets.resolve_toolset("whiteboard"):
            raise RuntimeError("Installed whiteboard tools did not register")

    path = Path(toolsets.__file__).with_name("model_tools.py")
    tree = ast.parse(path.read_text())
    names = {"_apply_toolset_selection", "_select_tool_names"}
    functions: list[ast.stmt] = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if {node.name for node in functions if isinstance(node, ast.FunctionDef)} != names:
        raise RuntimeError("Host selection contract unavailable; refusing trial install")
    namespace = {"Optional": Optional, "os": os, "resolve_toolset": toolsets.resolve_toolset,
                 "validate_toolset": toolsets.validate_toolset}
    # Only probe ordinary GUI runs, never inherit a dispatcher's lifecycle tool injection.
    os.environ.pop("HERMES_KANBAN_TASK", None)
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    all_names = sorted(set(toolsets.TOOLSETS) | set(registry.get_registered_toolset_names()))
    return all_names, toolsets.resolve_toolset, namespace["_select_tool_names"]


def verify(names, resolve, select, disabled=None):
    expected = sorted(name for name in names if WEB.isdisjoint(resolve(name)))
    if disabled is None:
        disabled = expected
    if disabled != expected:
        raise RuntimeError("disabled_toolsets does not match the resolved disjoint policy")
    actual = select(["web"], disabled, True)
    if actual != WEB:
        raise RuntimeError(f"Web pick must yield exactly web_search/web_extract; got {sorted(actual)}")
    for pick in [[name] for name in names] + [names]:
        # An exception is not assumed to mean refusal: unknown host logic fails closed too.
        extra = select(pick, disabled, True) - WEB
        if extra:
            raise RuntimeError(f"Unsafe effective tools for {pick}: {sorted(extra)}")
    return disabled


def main():
    names, resolve, select = host_selection()
    # Optional profile config read-back, checked before the plugin is enabled.
    disabled = None
    if len(sys.argv) == 2:
        import yaml
        config = yaml.safe_load(Path(sys.argv[1]).read_text())
        disabled = config["agent"]["disabled_toolsets"]
    elif len(sys.argv) != 1:
        raise RuntimeError("usage: trial-tool-policy.py [profile/config.yaml]")
    policy = verify(names, resolve, select, disabled)
    print(f"Verified {len(names)} single picks and their union; web pick exact", file=sys.stderr)
    print(json.dumps(policy))


if __name__ == "__main__":
    main()
