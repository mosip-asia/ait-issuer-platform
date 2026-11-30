"""The Package: a set laid out as it goes onto the VDR and into Certify, and read back as a set.

Part of the vc-lab module. Export Package writes, for one credential configuration id and version, the files as
uploaded, byte for byte, keeping their local addresses (http://vdr.localhost, http://cdn.localhost); template-sync makes
the credential file the Installation's when it stores it (ADR 0003). The layout:

    vdr/templates/<config id>/<version>/manifest.json       where the next two are (manifest.py)
    vdr/templates/<config id>/<version>/template.html
    vdr/templates/<config id>/<version>/background.png      (when a Background is loaded)
    certify/credentials/<config id>.json
    sample/sample.json                                      (not deployed; a fixed name, whatever the upload was called)

read() accepts exactly that layout, with the template and the Background wherever the manifest says, and gives the files
back as they are, so the set previews as the exported one did. Nothing here touches the disk.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile

from labset import MAX_UPLOAD, LabSet
from manifest import Manifest

_MANIFEST_PATH = re.compile(r"vdr/templates/[^/]+/[^/]+/manifest\.json")


def _folder(manifest: Manifest) -> str:
    return f"vdr/templates/{manifest.config_id}/{manifest.version}"


def _paths(manifest: Manifest) -> dict[str, str]:
    """Where the Package holds each file of the set: {slot: path}."""
    paths = {
        "template": f"{_folder(manifest)}/{manifest.template}",
        "credential": f"certify/credentials/{manifest.config_id}.json",
        "sample": "sample/sample.json",
    }
    if manifest.background is not None:
        paths["background"] = f"{_folder(manifest)}/{manifest.background}"
    return paths


def export(lab: LabSet, config_id: str, version: str) -> bytes:
    """The Package zip for a complete set. ValueError, with a plain reason, for a config id or version that breaks its
    pattern, or a config id that is not the credential file's key."""
    manifest = Manifest(config_id, version, "template.html", "background.png" if lab.background else None)
    key = lab.credential.value.get("credential_config_key_id")
    if key != config_id:
        raise ValueError(f"the credential configuration id {config_id!r} is not the credential file's "
                         f"credential_config_key_id ({key!r}); template-sync stores the file under that key, so they "
                         "must be the same")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{_folder(manifest)}/manifest.json", manifest.to_json())
        for slot, path in _paths(manifest).items():
            z.writestr(path, getattr(lab, slot).data)
    return out.getvalue()


def read(package: bytes) -> tuple[dict[str, tuple[str, bytes]], Manifest]:
    """The files a Package holds as a set ({slot: (filename, data)}, each checked as a request's file is) and its
    manifest. ValueError, with a plain reason, for anything but the layout."""
    try:
        z = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile:
        raise ValueError("package is not a zip file") from None
    with z:
        members = [m for m in z.infolist() if not m.is_dir()]
        if sum(m.file_size for m in members) > MAX_UPLOAD:
            raise ValueError(f"package unpacks to more than {MAX_UPLOAD // (1024 * 1024)} MB")
        names = {m.filename for m in members}
        manifests = [n for n in names if _MANIFEST_PATH.fullmatch(n)]
        if len(manifests) != 1:
            raise ValueError("a package holds one manifest.json, under vdr/templates/<config id>/<version>/")
        manifest = Manifest.from_json(z.read(manifests[0]))
        if manifests[0] != f"{_folder(manifest)}/manifest.json":
            raise ValueError(f"the manifest is at {manifests[0]!r}, not {_folder(manifest)}/manifest.json")
        paths = _paths(manifest)
        if unlisted := sorted(names - set(paths.values()) - {manifests[0]}):
            raise ValueError(f"the package holds {unlisted[0]!r}, which its manifest does not list")
        if absent := sorted(set(paths.values()) - names):
            raise ValueError(f"the package lacks {absent[0]!r}")
        files = {slot: (posixpath.basename(path), z.read(path)) for slot, path in paths.items()}
    LabSet.from_files(files)
    return files, manifest
