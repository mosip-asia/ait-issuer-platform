"""The configuration contract page (docs/project/issuer-v0.1/configuration-contract.md) against the Compose files.

Both directions: every service, image, environment variable, env file, mounted file, host port and Compose variable
of the root compose*.yaml files appears in the page's tables, in the section of the deployment that names the service
in its "**Deploy:**" line, and nothing in those tables is absent from the Compose files. A Deploy line names each file
with its services in brackets: `compose.mock.yaml` (`gateway`). A service defined in more than one file (an overlay
such as compose.mimoto.yaml or compose.traefik-tls.yaml) has the rows of every file. An env file's variables must be
the same in every installation. Every host port is named public or internal in the ingress allowlist.

Host only, no Docker. Needs PyYAML.
Run: python3 tests/test_configuration_contract.py
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = REPO_ROOT / "docs" / "project" / "issuer-v0.1" / "configuration-contract.md"
INSTALLATIONS = REPO_ROOT / "deploy"
INSTALLATION_NAMES = sorted(p.parent.parent.name for p in INSTALLATIONS.glob("*/certify/certify-installation.properties"))
NOT_DEPLOYED = {"compose.certify-build.yaml"}  # builds the plugin jar; no host runs it

SCOPES = {"installation", "shared", "environment"}
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)")


def load(name: str) -> dict:
    return yaml.safe_load((REPO_ROOT / name).read_text(encoding="utf-8")) or {}


def compose_files() -> list[str]:
    return sorted(p.name for p in REPO_ROOT.glob("compose*.yaml") if p.name not in NOT_DEPLOYED)


def definitions() -> dict[str, list[tuple[str, dict]]]:
    """Every service, with each file that defines it and that file's spec of it."""
    found: dict[str, list[tuple[str, dict]]] = {}
    for name in compose_files():
        for service, spec in (load(name).get("services") or {}).items():
            found.setdefault(service, []).append((name, spec or {}))
    return found


def repo_path(source: str) -> str:
    """A Compose path, relative to the repository root where every Compose file is, the installation written <name>."""
    source = re.sub(r"\$\{INSTALLATION[^}]*\}", "<name>", source)
    return source if source.startswith("/") else posixpath.normpath(source)


def scope_of(text: str) -> str:
    if "${INSTALLATION" in text:
        return "installation"
    return "environment" if "${" in text else "shared"


def env_file_scopes(path: Path) -> tuple[tuple[str, str], ...]:
    """Each variable an env file sets, with its scope: environment when its value is a ${…} that .env can override,
    else installation, since the file is the installation's."""
    scopes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, value = line.split("=", 1)
            scopes.append((name, "environment" if "${" in value else "installation"))
    return tuple(sorted(scopes))


def env_files(spec: dict) -> list[str]:
    return [entry if isinstance(entry, str) else entry["path"] for entry in spec.get("env_file", [])]


def volume_names() -> dict[str, str]:
    """Each top-level named volume, with the name Compose gives it (its `name:`, or its key when it has none)."""
    found: dict[str, str] = {}
    for name in compose_files():
        for volume, spec in (load(name).get("volumes") or {}).items():
            found[volume] = (spec or {}).get("name", volume)
    return found


def service_rows(service: str, spec: dict) -> set[tuple[str, str, str, str, str]]:
    """(service, kind, name, source, scope) for every env, env_file, mount and port of one file's spec."""
    rows = set()
    for item in spec.get("environment", []):
        name, value = item.split("=", 1) if "=" in item else (item, "${" + item + "}")
        rows.add((service, "env", name, "", scope_of(value)))
    for env_file in env_files(spec):
        rows.add((service, "env_file", repo_path(env_file), "", "installation"))
        key_sets = {env_file_scopes(REPO_ROOT / repo_path(env_file).replace("<name>", n)) for n in INSTALLATION_NAMES}
        assert len(key_sets) == 1, f"{env_file} names different variables or scopes per installation: {key_sets}"
        for name, scope in key_sets.pop():
            rows.add((service, "env", name, "", scope))
    for volume in spec.get("volumes", []):
        if isinstance(volume, dict):
            source, target = volume["source"], volume["target"]
        else:  # short form; ${INSTALLATION:?message} carries a colon of its own
            source, target = re.sub(r"\$\{INSTALLATION[^}]*\}", "${INSTALLATION}", volume).split(":")[:2]
        if "/" in source:
            rows.add((service, "mount", target, repo_path(source), scope_of(source)))
        else:
            rows.add((service, "mount", target, source, scope_of(volume_names()[source])))
    for port in spec.get("ports", []):
        rows.add((service, "port", str(port), "", scope_of(str(port))))
    return rows


def compose_rows() -> set[tuple[str, str, str, str, str]]:
    return {row for service, defs in definitions().items() for _, spec in defs for row in service_rows(service, spec)}


def compose_variables(services: set[str]) -> set[str]:
    """Every ${VARIABLE} Compose interpolates for these services: in their specs, in their env files, the environment
    entries passed through without a value, and the top level (project name, networks, volumes) of their files."""
    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            found.update(VARIABLE.findall(node))

    files = set()
    for service in services:
        for name, spec in definitions()[service]:
            files.add(name)
            walk(spec)
            found.update(item for item in spec.get("environment", []) if "=" not in item)
            for env_file in env_files(spec):
                for installation in INSTALLATION_NAMES:
                    found.update(VARIABLE.findall(
                        (REPO_ROOT / repo_path(env_file).replace("<name>", installation)).read_text(encoding="utf-8")))
    for name in files:
        walk({key: value for key, value in load(name).items() if key not in ("services", "include")})
    return found



def sections() -> dict[str, str]:
    """Every "## Heading" of the page: its text, from the heading line to the next one."""
    text = PAGE.read_text(encoding="utf-8").replace("\r\n", "\n")
    parts = re.split(r"\n## (.+)\n", "\n" + text)
    return {parts[i].strip(): f"\n## {parts[i]}\n{parts[i + 1]}" for i in range(1, len(parts), 2)}


def cells(line: str) -> list[str]:
    return [cell.strip().replace("`", "") for cell in line.strip().strip("|").split("|")]


def tables(text: str) -> list[list[dict[str, str]]]:
    """Every Markdown table in the text, each a list of rows keyed by the header's cells."""
    found, lines = [], text.split("\n")
    i = 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            header, rows, i = cells(lines[i]), [], i + 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(dict(zip(header, cells(lines[i]))))
                i += 1
            found.append(rows)
        else:
            i += 1
    return found


def subsections(text: str) -> dict[str, str]:
    parts = re.split(r"\n### (.+)\n", text)
    return {parts[i].replace("`", "").strip(): parts[i + 1] for i in range(1, len(parts), 2)}


def deployments() -> dict[str, dict[str, set[str]]]:
    """Each deployment section, from its Deploy line: every Compose file it names, with the services in brackets."""
    found: dict[str, dict[str, set[str]]] = {}
    for heading, text in sections().items():
        line = re.search(r"^\*\*Deploy:\*\* (.+)$", text, re.M)
        if line:
            groups = re.findall(r"`(compose[\w.-]*\.yaml)` \(([^)]*)\)", line.group(1))
            found[heading] = {}
            for name, inside in groups:
                services = {s for s in re.findall(r"`([^`]+)`", inside) if not s.endswith(".yaml")}
                found[heading].setdefault(name, set()).update(services)
    return found


def deployed_services(heading: str) -> set[str]:
    return set().union(*deployments()[heading].values())


def header_tables(heading: str, column: str) -> list[list[dict[str, str]]]:
    """The tables of a section with a column of that name, whatever subsection they sit in."""
    return [table for table in tables(sections()[heading]) if table and column in table[0]]


def page_rows() -> set[tuple[str, str, str, str, str]]:
    """The per-service tables (a Kind column) of each deployment section, under the heading of their service."""
    rows = set()
    for heading in deployments():
        for title, body in subsections(sections()[heading]).items():
            for table in tables(body):
                if not table or "Kind" not in table[0]:
                    continue
                assert title in deployed_services(heading), f"the table under '{title}' in {heading} is not a " \
                                                            f"service its Deploy line names"
                for row in table:
                    rows.add((title, row["Kind"], row["Name"], row["Source"] if row["Kind"] == "mount" else "",
                              row["Scope"]))
    return rows



def test_both_installations_are_found() -> None:
    assert {"ait", "hackathon"} <= set(INSTALLATION_NAMES), INSTALLATION_NAMES


def test_every_deploy_line_names_files_that_exist_and_services_they_define() -> None:
    for heading, files in deployments().items():
        assert files, f"{heading}'s Deploy line names no `compose….yaml` (`service`) group"
        for name, services in files.items():
            assert (REPO_ROOT / name).is_file(), f"{heading} deploys {name}, which does not exist"
            defined = set(load(name).get("services") or {})
            assert services <= defined, f"{heading}: {sorted(services - defined)} are not services of {name}"


def test_every_service_belongs_to_exactly_one_deployment() -> None:
    claimed: dict[str, list[str]] = {}
    for heading in deployments():
        for service in deployed_services(heading):
            claimed.setdefault(service, []).append(heading)
    twice = {service: headings for service, headings in claimed.items() if len(headings) > 1}
    assert not twice, f"named by more than one Deploy line: {twice}"
    missing = sorted(set(definitions()) - set(claimed))
    assert not missing, f"in the Compose files, named by no Deploy line: {missing}"


def test_every_deployment_says_what_it_needs() -> None:
    for heading in deployments():
        assert "**Needs from the other deployments:**" in sections()[heading], f"{heading} does not say what it needs"


def expected_image(defs: list[tuple[str, dict]]) -> str:
    image = next((spec["image"] for _, spec in defs if "image" in spec), None)
    build = next((spec["build"] for _, spec in defs if "build" in spec), None)
    built = None
    if build is not None:
        context, dockerfile = (build, "Dockerfile") if isinstance(build, str) else \
            (build.get("context", "."), build.get("dockerfile", "Dockerfile"))
        built = "built from " + posixpath.normpath(posixpath.join(context, dockerfile))
    return ", ".join(part for part in (image, built) if part)


def test_each_section_lists_its_services_with_their_images() -> None:
    for heading in deployments():
        listed = {row["Compose service"]: row["Image"]
                  for table in header_tables(heading, "Compose service") for row in table}
        assert set(listed) == deployed_services(heading), (heading, sorted(set(listed) ^ deployed_services(heading)))
        for service, image in listed.items():
            assert image == expected_image(definitions()[service]), (service, image, expected_image(definitions()[service]))


def test_every_env_env_file_mount_and_port_is_in_the_page_and_nothing_else() -> None:
    expected, listed = compose_rows(), page_rows()
    assert all(row[4] in SCOPES for row in listed), [row for row in listed if row[4] not in SCOPES]
    missing, extra = sorted(expected - listed), sorted(listed - expected)
    assert not missing and not extra, f"in Compose, not in the page: {missing}\nin the page, not in Compose: {extra}"


def test_each_section_lists_the_compose_variables_of_its_services_and_nothing_else() -> None:
    for heading in deployments():
        expected = compose_variables(deployed_services(heading))
        listed = {row["Variable"] for table in header_tables(heading, "Variable") for row in table}
        assert expected == listed, \
            f"{heading}: in Compose only: {sorted(expected - listed)}; in the page only: {sorted(listed - expected)}"


def test_every_compose_file_the_page_names_exists() -> None:
    named = set(re.findall(r"`(compose[\w.-]*\.yaml)`", PAGE.read_text(encoding="utf-8")))
    missing = sorted(name for name in named if not (REPO_ROOT / name).is_file())
    assert not missing, f"the page names Compose files that do not exist: {missing}"


def host_port(binding: str) -> str:
    """The published host port of a short-form binding, [ip:]host:container[/protocol]; a ${VARIABLE} stays whole."""
    parts = re.sub(r"\$\{[^}]*\}", lambda m: m.group(0).replace(":", "\0"), binding.split("/")[0]).rsplit(":", 2)
    return (parts[-2] if len(parts) > 1 else parts[0]).replace("\0", ":")


def test_the_host_port_is_read_from_every_binding_form() -> None:
    for binding, port in (("9080:8080", "9080"), ("9080:8080/tcp", "9080"), ("127.0.0.1:9080:8080", "9080"),
                          ("[::1]:9080:8080", "9080"), ("${TRAEFIK_WEB_PORT}:80", "${TRAEFIK_WEB_PORT}"),
                          ("${WEB_PORT:-80}:80", "${WEB_PORT:-80}")):
        assert host_port(binding) == port, (binding, host_port(binding))


def test_every_host_port_is_public_or_internal_in_the_allowlist() -> None:
    rows = [row for table in tables(sections()["Ingress allowlist"]) for row in table if row.get("Host port")]
    listed = {row["Host port"].split(" ")[0]: row for row in rows}
    ports = {host_port(str(port)): service
             for service, defs in definitions().items() for _, spec in defs for port in spec.get("ports", [])}
    assert set(listed) == set(ports), sorted(set(listed) ^ set(ports))
    for port, service in ports.items():
        assert listed[port]["Service"] == service, (port, listed[port]["Service"], service)
        assert service in deployed_services(listed[port]["Deployment"]), (port, listed[port]["Deployment"])
        assert listed[port]["Exposure"] in {"public", "internal"}, (port, listed[port]["Exposure"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
