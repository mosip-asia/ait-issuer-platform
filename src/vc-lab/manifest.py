"""manifest.json: what a version folder holds, the same file in the Package and on the VDR.

Part of the vc-lab module. Export Package writes it and Load Package reads it, both through Manifest, which checks every
field when it is made: a Manifest is always one Export Package could place and the Wallet's print could follow. The
shape, with nothing else in it:

    {"format": "vc-lab-package", "formatVersion": 1, "credentialConfigId": "ait-transcript", "version": "v1",
     "components": {"template": "template.html", "background": "background.png" | null}}

The components' paths are relative to the manifest. Nothing here touches the disk.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

FORMAT = "vc-lab-package"
FORMAT_VERSION = 1
_CONFIG_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_VERSION = re.compile(r"v[1-9][0-9]*")
_PATH = re.compile(r"[a-z0-9_-]+(/[a-z0-9_-]+)*\.(html|png)")


@dataclass(frozen=True)
class Manifest:
    config_id: str
    version: str
    template: str  # the template's path
    background: str | None  # the Background's path; None when there is no Background

    def __post_init__(self) -> None:
        """ValueError, with a plain reason, for a field that breaks its pattern."""
        if not _CONFIG_ID.fullmatch(self.config_id):
            raise ValueError(f"the credential configuration id {self.config_id!r} must be lowercase letters and digits "
                             "with single hyphens between them, such as ait-transcript, and no spaces")
        if not _VERSION.fullmatch(self.version):
            raise ValueError(f"the version {self.version!r} must be v and a number from 1, such as v1, and no spaces")
        _check_path("template", self.template, "html")
        if self.background is not None:
            _check_path("background", self.background, "png")

    def to_json(self) -> bytes:
        return json.dumps({
            "format": FORMAT, "formatVersion": FORMAT_VERSION,
            "credentialConfigId": self.config_id, "version": self.version,
            "components": {"template": self.template, "background": self.background},
        }, indent=2).encode("utf-8")

    @classmethod
    def from_json(cls, data: bytes) -> Manifest:
        """The Manifest in a manifest.json. ValueError, with a plain reason, for anything but the shape."""
        try:
            raw = json.loads(data.decode("utf-8"))
        except ValueError as e:
            raise ValueError(f"manifest.json is not JSON: {e}") from None
        if not isinstance(raw, dict):
            raise ValueError("manifest.json must be an object")
        if raw.get("format") != FORMAT:
            raise ValueError(f"manifest.json's format must be {FORMAT!r}, not {raw.get('format')!r}")
        if type(raw.get("formatVersion")) is not int or raw["formatVersion"] != FORMAT_VERSION:
            raise ValueError(f"manifest.json's formatVersion must be {FORMAT_VERSION}, not {raw.get('formatVersion')!r}")
        components = raw.get("components")
        if not isinstance(components, dict):
            raise ValueError("manifest.json's components must be an object with exactly template and background")
        if set(components) != {"template", "background"}:
            raise ValueError("manifest.json's components must be exactly template and background, "
                             f"not {sorted(components)}")
        if unknown := sorted(set(raw) - {"format", "formatVersion", "credentialConfigId", "version", "components"}):
            raise ValueError(f"manifest.json holds {unknown[0]!r}, which is not part of it")
        for key, value in (("credentialConfigId", raw.get("credentialConfigId")), ("version", raw.get("version")),
                           ("template", components["template"])):
            if not isinstance(value, str):
                raise ValueError(f"manifest.json's {key} must be text, not {value!r}")
        if not isinstance(components["background"], (str, type(None))):
            raise ValueError(f"manifest.json's background must be text or null, not {components['background']!r}")
        return cls(raw["credentialConfigId"], raw["version"], components["template"], components["background"])


def _check_path(role: str, path: str, extension: str) -> None:
    match = _PATH.fullmatch(path)
    if match and match[2] == extension:
        return
    if "//" in path:
        cause = "is an address"
    elif ".." in path:
        cause = "holds '..'"
    elif re.search(r"\s", path):
        cause = "holds a space"
    else:
        cause = "breaks the rule"
    raise ValueError(f"the {role}'s path {path!r} {cause}: it must be relative to manifest.json, of lowercase letters, "
                     f"digits, '-', '_' and '/', ending in .{extension}")
