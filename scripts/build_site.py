"""Build the static site that serves every module at its IRI.

For each ``ontologies/<module>.ttl`` it writes ``OUT/<module>/<version>/`` as
``index.ttl`` (the source, byte for byte), ``index.jsonld``, ``index.owl``
(RDF/XML) and ``index.html`` (pyLODE), copies those files to ``OUT/<module>/``
(the latest version), and writes ``OUT/index.html`` listing the modules. A
version directory, once written, never changes: a source that differs from a
published version fails the build. Every RDF file written is parsed back and
must hold as many triples as its source.

Run::

    uv run --no-project --with rdflib --with pylode==3.6.1 python scripts/build_site.py OUT

Exits non-zero on any failure.
"""

from __future__ import annotations

import html
import shutil
import sys
from pathlib import Path

from rdflib import OWL, RDF, Graph, URIRef

REPO = Path(__file__).resolve().parent.parent
IRI_BASE = "https://growgraph.dev/ontologies/"
FORMATS = {"jsonld": "json-ld", "owl": "xml"}


class BuildError(Exception):
    """A module that cannot be published as it stands."""


def module_version(module: str, graph: Graph) -> str:
    """The module's ``owl:versionInfo``, after checking its IRI and version IRI."""
    iri = URIRef(IRI_BASE + module)
    ontologies = set(graph.subjects(RDF.type, OWL.Ontology))
    if ontologies != {iri}:
        raise BuildError(f"{module}: expected one owl:Ontology <{iri}>, found {sorted(ontologies)}")
    versions = [str(v) for v in graph.objects(iri, OWL.versionInfo)]
    if len(versions) != 1:
        raise BuildError(f"{module}: expected one owl:versionInfo, found {versions}")
    version = versions[0]
    version_iri = URIRef(f"{iri}/{version}")
    if (iri, OWL.versionIRI, version_iri) not in graph:
        raise BuildError(f"{module}: owl:versionIRI is not <{version_iri}>")
    return version


def write_module(source: Path, target: Path, graph: Graph, page: str) -> None:
    """Write one directory of the module and check what was written."""
    target.mkdir(parents=True, exist_ok=True)
    (target / "index.ttl").write_bytes(source.read_bytes())
    for ext, fmt in FORMATS.items():
        path = target / f"index.{ext}"
        graph.serialize(destination=path, format=fmt)
        n = len(Graph().parse(path, format=fmt))
        if n != len(graph):
            raise BuildError(f"{path}: {n} triples parsed back, the source has {len(graph)}")
    (target / "index.html").write_text(page, encoding="utf-8")


def build(out: Path) -> list[tuple[str, str]]:
    """Build every module into ``out``; return (module, version) pairs."""
    from pylode import OntPub  # imported here: the checks above need only rdflib

    built = []
    for source in sorted((REPO / "ontologies").glob("*.ttl")):
        module = source.stem
        graph = Graph().parse(source, format="turtle")
        version = module_version(module, graph)
        versioned = out / module / version
        published = versioned / "index.ttl"
        if published.exists():
            if published.read_bytes() != source.read_bytes():
                raise BuildError(
                    f"{module}: {version} is already published with other content; "
                    "the module changed without a version bump"
                )
        else:
            page = OntPub(ontology=source).make_html()
            write_module(source, versioned, graph, page)
        # The latest directory copies the version's files, so a rebuild changes nothing
        # (serialising again would mint new blank-node ids).
        for path in versioned.iterdir():
            shutil.copyfile(path, out / module / path.name)
        built.append((module, version))
    (out / ".nojekyll").touch()
    (out / "index.html").write_text(index_page(out, built), encoding="utf-8")
    return built


def index_page(out: Path, built: list[tuple[str, str]]) -> str:
    """A plain page listing each module, its latest version and older versions."""
    rows = []
    for module, latest in built:
        older = sorted(
            (p.name for p in (out / module).iterdir() if p.is_dir() and p.name != latest),
            key=lambda v: tuple(int(x) for x in v.split(".")),
            reverse=True,
        )
        links = " ".join(f'<a href="{module}/{v}/">{v}</a>' for v in older)
        rows.append(
            f'<tr><td><a href="{module}/">{html.escape(module)}</a></td>'
            f"<td><code>{IRI_BASE}{module}</code></td><td>{latest}</td><td>{links}</td></tr>"
        )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        "<title>GrowGraph ontologies</title></head><body><h1>GrowGraph ontologies</h1>"
        "<p>Each IRI serves Turtle, JSON-LD or RDF/XML by content negotiation, and this "
        "documentation to a browser. Licence: CC BY 4.0.</p>"
        "<table><tr><th>Module</th><th>IRI</th><th>Latest</th><th>Earlier</th></tr>"
        + "".join(rows)
        + "</table></body></html>\n"
    )


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        built = build(Path(sys.argv[1]))
    except BuildError as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 1
    for module, version in built:
        print(f"ok   {module} {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
