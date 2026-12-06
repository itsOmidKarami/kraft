"""An add-on's ACP entries: `harnesses/<name>.yaml`, served as provider
`<namespace>:<name>`.

An add-on never chooses an executable. Its entry is `kind: acp` and names no
`command`; the operator's `harnesses.yaml` profile that selects it gives the
whole command line in `executable:`. Everything else in the entry
(`tool_names`, `asks_everything`, `launch_env` and the rest) is the add-on's,
and the review shows each of those fields as Reach.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import yaml

from kraft.config import bounded_yaml

if TYPE_CHECKING:
    from kraft.addons.load import InstalledAddon
    from kraft.harness import Harness

DIR = "harnesses/"


class EntryError(ValueError):
    pass


def parse(text: str, rel: str) -> dict:
    """An add-on entry file's mapping, refused unless it is a `kind: acp`
    entry with no `command` whose `id` is its file name."""
    try:
        data = bounded_yaml(text, [20_000])
    except (ValueError, yaml.YAMLError) as exc:
        raise EntryError(f"{rel}: cannot parse: {exc}") from exc
    if not isinstance(data, dict):
        raise EntryError(f"{rel}: expected a mapping")
    if data.get("kind") != "acp":
        raise EntryError(f"{rel}: an add-on ships only `kind: acp` entries")
    if "command" in data or "command_resume" in data:
        raise EntryError(
            f"{rel}: 'command' is refused: an add-on never chooses an executable; the "
            "harnesses.yaml profile that selects this entry names it in `executable:`"
        )
    stem = PurePosixPath(rel).stem
    if data.get("id") != stem:
        raise EntryError(f"{rel}: id {data.get('id')!r} does not match its file name {stem!r}")
    return data


def build(text: str, rel: str, namespace: str) -> Harness:
    """The entry at `rel` as the provider `<namespace>:<name>`; `EntryError`
    in the entry's own words when it does not load."""
    from kraft.harness import Harness, HarnessError

    data = parse(text, rel)
    try:
        h = Harness.from_mapping(data, where=rel, unbound=True)
    except HarnessError as exc:
        raise EntryError(str(exc)) from exc
    return replace(h, id=f"{namespace}:{h.id}")


def entries(addons: Sequence[InstalledAddon]) -> tuple[dict[str, Harness], dict[str, str]]:
    """Every loaded add-on's entries by provider id, and the ones that did not
    read, with why. A later add-on of one namespace wins (`for_item` puts a
    pinned one last)."""
    from kraft.addons import fetch

    valid: dict[str, Harness] = {}
    invalid: dict[str, str] = {}
    for addon in addons:
        if addon.left_out is not None or addon.repo_id is not None:
            continue  # a repo library ships none (`repo_library.check`)
        try:
            store = fetch.open_store(addon.root)
            for rel in store.paths(DIR):
                provider = f"{addon.namespace}:{PurePosixPath(rel).stem}"
                try:
                    valid[provider] = build(store.read(rel).decode(), rel, addon.namespace)
                    invalid.pop(provider, None)
                except (EntryError, fetch.StoreMismatch, UnicodeDecodeError) as exc:
                    invalid[provider] = f"add-on {addon.id}: {exc}"
                    valid.pop(provider, None)
        except fetch.StoreMismatch:
            continue  # the add-on's own load check reports it
    return valid, invalid


def is_addon_provider(provider: str) -> bool:
    return ":" in provider
