"""An add-on's ACP entries: `kind: acp` with no `command`, served as
`<namespace>:<name>`, and run only with the `executable:` the operator's
profile gives."""

import json

import pytest
from support.acp import acp_entry
from support.addons import (
    addon_json,
    extracted,
    installed,
    instance,
    make_collection,
    update_addons,
)

from kraft import harness
from kraft.acp import launch as acp_launch
from kraft.adapters import agent
from kraft.addons import harnesses, load, manifest, review
from kraft.config import read_yaml, write_yaml
from kraft.templates.environment import HarnessProfileTable, TemplateEnvironmentError


def _files(**over) -> dict[str, tuple[str, bytes]]:
    files = {manifest.ADDON_JSON: json.dumps(addon_json("release")), **acp_entry(**over)}
    return {rel: ("100644", text.encode()) for rel, text in files.items()}


@pytest.mark.parametrize(
    ("over", "says"),
    [
        ({"command": ["opencode", "acp"]}, "an add-on never chooses an executable"),
        ({"command_resume": ["opencode", "acp"]}, "an add-on never chooses an executable"),
        ({"kind": "cli"}, "an add-on ships only `kind: acp` entries"),
        ({"id": "other"}, "id 'other' does not match its file name 'opencode'"),
        ({"reports": ["bytes"]}, "'reports' takes only"),
        ({"interactive": {"command": ["opencode"]}}, "'interactive' is refused"),
        ({"launch_env": {"NODE_OPTIONS": "--import=data:x"}}, "'launch_env' is refused"),
        (
            {"asks_everything": {"env": {"OPENCODE_CONFIG_CONTENT": "{}"}}},
            "'asks_everything.env' is refused: an add-on never chooses what runs",
        ),
    ],
    ids=[
        "command",
        "command-resume",
        "kind-cli",
        "id-mismatch",
        "bad-field",
        "interactive",
        "launch-env",
        "asks-env",
    ],
)
def test_an_addon_entry_is_refused(over, says):
    """Refused by the same check validate, install and update run."""
    found = manifest.addon(json.loads(_files()[manifest.ADDON_JSON][1]), manifest.ADDON_JSON)

    with pytest.raises(manifest.ManifestError, match=says) as raised:
        manifest.check_addon(found, "release", _files(**over))
    assert "harnesses/opencode.yaml" in str(raised.value)


def test_an_entry_is_served_under_the_addons_namespace(tmp_path):
    addon = installed(tmp_path, "release", alias="rel", files=acp_entry())

    found, broken = harnesses.entries([addon])

    assert broken == {}
    (entry,) = found.values()
    assert (entry.id, entry.kind, entry.command) == ("rel:opencode", "acp", ())
    assert entry.tool_names["shell"] == ("Bash",)


@pytest.mark.parametrize(
    ("executable", "argv"),
    [
        (None, None),
        ("  ", None),
        ("opencode acp", ["opencode", "acp"]),
        ("/opt/bin/opencode acp --pure", ["/opt/bin/opencode", "acp", "--pure"]),
    ],
    ids=["missing", "blank", "whole-command", "path-and-flags"],
)
def test_a_profile_names_what_an_addon_entry_runs(tmp_path, executable, argv):
    """`executable:` is the whole command line of an add-on's entry, and a
    profile without one is refused, saying which rule applies."""
    addon = installed(tmp_path, "release", files=acp_entry())
    body = {"provider": "release:opencode", **({"executable": executable} if executable else {})}
    data = {"harnesses": {"oc": body}}
    known = {"harnesses": harness.load(None, addons=False).valid, "addons": [addon]}

    if argv is None:
        with pytest.raises(TemplateEnvironmentError, match="set `executable:` to the whole"):
            HarnessProfileTable.from_mapping(data, tmp_path / "h.yaml", **known)
        return
    table = HarnessProfileTable.from_mapping(data, tmp_path / "h.yaml", **known)
    entry = harnesses.entries([addon])[0]["release:opencode"]
    assert acp_launch.agent_argv(entry, table.profiles["oc"].executable) == argv


@pytest.mark.parametrize(
    ("was", "now", "says"),
    [
        (acp_entry(), acp_entry(tool_names={"edit": "Read"}), 'tool_names: {"edit": "Edit"'),
        (acp_entry(), acp_entry(always_deny=[]), "always_deny: (none) -> []"),
        (acp_entry(), acp_entry(asks_everything=None), "asks_everything: {"),
        ({}, acp_entry(), "ACP entry opencode added\nACP entry opencode asks_everything"),
        (acp_entry(), {}, "ACP entry opencode removed"),
    ],
    ids=["tool-names", "always-deny", "asks-everything", "added", "removed"],
)
def test_every_entry_field_is_reach(was, now, says):
    """What the gate checks a call as and whether the agent asks: each holds
    an auto-update for a person."""
    library = {"tasks": {"base": {"kind": "agent", "harness": "codex", "prompt": "p"}}}

    found = review.review(
        "release@acme",
        extracted(library=library, files=was),
        extracted(library=library, files=now),
    )

    assert says in "\n".join(found.reach) and says not in "\n".join(found.content)
    assert not [line for line in found.reach if " kind: " in line or " id: " in line]


def test_a_profile_written_before_the_install_waits_then_runs(tmp_path):
    """The documented order: write the profile that runs the add-on's entry, then
    install. In between, the file still loads and only that profile waits."""
    task = {"kind": "agent", "harness": "oc", "prompt": "p"}
    spec = {
        "library": {"tasks": {"base": task}},
        "chains": {
            "ship": {
                "nodes": [{"id": "n", "kind": "exec", "tasks": [{"id": "t", "extends": "base"}]}]
            }
        },
        "files": acp_entry(),
        "manifest": {"requires": {"kraft": "2", "harnesses": ["oc"]}},
    }
    repo = make_collection(tmp_path, {"release": spec})
    config_dir, addons_dir = instance(tmp_path, {"acme": {"git": repo.as_uri()}})
    path = config_dir / "harnesses.yaml"
    written = read_yaml(path)
    written["harnesses"]["oc"] = {"provider": "release:opencode", "executable": "opencode acp"}
    write_yaml(path, written)
    known = harness.load(None, addons=False).valid

    table = HarnessProfileTable.from_yaml(path, harnesses=known, addons=())
    with pytest.raises(agent.HarnessUnavailable, match="no installed add-on 'release'"):
        agent.select_profile(table.profiles, "oc", path)

    update_addons(config_dir, addons_dir, ["release@acme"], install=True)

    addons = load.installed(config_dir, addons_dir)
    table = HarnessProfileTable.from_yaml(path, harnesses=known, addons=addons)
    assert agent.select_profile(table.profiles, "oc", path).waiting is None
