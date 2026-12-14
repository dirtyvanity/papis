from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from papis.testing import TemporaryConfiguration, TemporaryLibrary


def test_bibtex_attachments(tmp_config: TemporaryConfiguration, tmp_path: Path) -> None:
    from papis.importer import fetch_importers
    from papis.importer.bibtex import BibTeXImporter

    folder = tmp_path / "files" / "42"
    folder.mkdir(parents=True)
    pdf = folder / "A paper.pdf"
    pdf.touch()
    note = folder / "note.txt"
    note.touch()
    bib = tmp_path / "library.bib"
    bib.write_text(
        "@article{demo, title={Demo}, "
        "file={Full Text:files/42/A paper.pdf:application/pdf;"
        "files/42/note.txt;PDF:files/42/A paper.pdf:application/pdf;"
        "missing.pdf}}")

    importer = BibTeXImporter.match(str(bib))
    assert importer is not None
    importer.fetch()
    assert importer.ctx.data["title"] == "Demo"
    assert importer.ctx.files == [str(pdf), str(note)]

    metadata = BibTeXImporter(str(bib))
    fetch_importers([metadata], download_files=False)
    assert metadata.ctx.files == []


def test_bibtex_attachment_scope(tmp_config: TemporaryConfiguration,
                                 tmp_path: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    from papis.importer.bibtex import BibTeXImporter

    folder = tmp_path / "export"
    folder.mkdir()
    outside = tmp_path / "outside.pdf"
    outside.touch()
    bib = folder / "library.bib"
    bib.write_text(
        f"@article{{demo, title={{Demo}}, file={{../outside.pdf;{outside}}}}}")
    importer = BibTeXImporter(str(bib))
    importer.fetch()
    assert importer.ctx.files == []

    (folder / "paper.pdf").touch()
    source = "@article{demo, title={Demo}, file={paper.pdf}}"
    bib.write_text(source)
    monkeypatch.chdir(folder)
    monkeypatch.setattr("papis.downloaders.download_document",
                        lambda *args, **kwargs: str(bib))
    for uri in (source, "https://example.org/library.bib"):
        matched = BibTeXImporter.match(uri)
        assert matched is not None
        matched.fetch()
        assert matched.ctx.data["title"] == "Demo"
        assert matched.ctx.files == []


@pytest.mark.parametrize(("field", "move"), [
    ("Full Text:files/Part 1: notes.txt:text/plain", False),
    ("PDF:C:notes.txt:text/plain", False),
    ("alias.txt", False),
    ("Full Text:files/paper.txt:text/plain", True),
])
def test_bibtex_attachment_move(tmp_library: TemporaryLibrary,
                                tmp_path: Path,
                                field: str,
                                move: bool) -> None:
    import os
    from pathlib import Path

    import papis.database
    from papis.commands.add import cli
    from papis.importer.bibtex import BibTeXImporter
    from papis.testing import PapisRunner

    notes = tmp_path / "notes.txt"
    notes.write_bytes(b"unrelated")
    folder = tmp_path / "files"
    folder.mkdir()
    paper = folder / "paper.txt"
    if "Part 1:" in field:
        if os.name == "nt":
            pytest.skip("Colons are not valid in Windows filenames")
        paper = folder / "Part 1: notes.txt"
    paper.write_bytes(b"intended")

    alias = tmp_path / "alias.txt"
    if field == alias.name:
        try:
            alias.symlink_to(notes)
        except OSError as exc:
            pytest.skip(f"Cannot create a symlink: {exc}")

    bib = tmp_path / "library.bib"
    bib.write_text("@article{demo, title={Demo}, author={Tester}, file={"
                   + field + "}}")
    importer = BibTeXImporter.match(str(bib))
    assert importer is not None
    importer.fetch()
    result = PapisRunner().invoke(
        cli, ["--batch", "--move", "--from", "bibtex", str(bib)])
    assert result.exit_code == 0, result.output
    assert notes.read_bytes() == b"unrelated"
    if field == alias.name:
        assert alias.is_symlink()
        assert alias.read_bytes() == b"unrelated"

    doc, = papis.database.get().query_dict({"title": "Demo"})
    if move:
        assert importer.ctx.files == [str(paper)]
        assert not paper.exists()
        copied, = doc.get_files()
        assert Path(copied).read_bytes() == b"intended"
    else:
        assert importer.ctx.files == []
        assert paper.read_bytes() == b"intended"
        assert doc.get_files() == []


def test_context(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import Context

    ctx = Context()
    assert ctx.data == {}
    assert ctx.files == []
    assert not ctx

    ctx.files = ["a"]
    assert ctx

    ctx.files = []
    ctx.data["key"] = 42
    assert ctx


def test_custom_context_importer(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import Context, Importer

    class CustomContext(Context):
        def __init__(self) -> None:
            super().__init__()
            self.extra = ""

    class CustomContextImporter(Importer):
        ctx: CustomContext  # ty: ignore[incompatible-mutable-override]

        def __init__(self, uri: str = "", **kwargs: Any) -> None:
            super().__init__(uri=uri, name="SimpleImporter", ctx=CustomContext())

        @classmethod
        def match(cls, uri: str) -> CustomContextImporter:
            importer = CustomContextImporter(uri=uri, ctx=CustomContext())
            return importer

        def fetch(self) -> None:
            self.ctx.extra = "foobar"

    importer = CustomContextImporter()
    assert importer.ctx.extra == ""
    importer.fetch()
    assert importer.ctx.extra == "foobar"


def test_cache(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import Importer, cache

    data = {"time": time.time()}

    class SimpleImporter(Importer):

        def __init__(self, uri: str = "", **kwargs: Any) -> None:
            super().__init__(uri=uri, name="SimpleImporter", **kwargs)

        @classmethod
        def match(cls, uri: str) -> SimpleImporter:
            importer = SimpleImporter(uri=uri)
            importer.ctx.data = data
            return importer

        @cache
        def fetch(self) -> None:
            time.sleep(0.1)
            self.ctx.data = {"time": time.time()}

    importer = SimpleImporter()
    importer.fetch()
    assert importer.ctx
    assert not importer.ctx.data["time"] == data["time"]

    importer = SimpleImporter.match("uri")
    importer.fetch()
    assert importer.ctx.data["time"] == data["time"]


def test_get_importer(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import Importer, get_available_importers, get_importer_by_name
    from papis.plugin import PluginNotFoundError

    names = get_available_importers()
    assert isinstance(names, list)
    assert names

    for name in names:
        cls = get_importer_by_name(name)
        assert issubclass(cls, Importer)

    with pytest.raises(PluginNotFoundError):
        _ = get_importer_by_name("this_is_not_a_known_importer_hopefully")


def test_get_matching_importers_by_name(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import get_matching_importers_by_name
    from papis.importer.doi import DOIImporter

    name_and_uris = [
        # 1. a valid importer name + valid uri
        ("doi", "10.1103/physrevb.89.140501"),
        # 2. a valid importer name + invalid uri
        ("doi", "this_does_not_look_like_a_doi_hopefully"),
        # 3. an invalid importer name
        ("this_importer_does_not_exist", "unknown"),
        # 4. a downloader name + valid uri
        ("usenix",
         "https://www.usenix.org/conference/usenixsecurity22/presentation/bulekov"),
    ]

    importers = get_matching_importers_by_name(name_and_uris)
    assert len(importers) == 1
    assert isinstance(importers[0], DOIImporter)

    from papis.downloaders.usenix import USENIXDownloader

    importers = get_matching_importers_by_name(name_and_uris, include_downloaders=True)
    assert len(importers) == 2
    assert isinstance(importers[0], DOIImporter)
    assert isinstance(importers[1], USENIXDownloader)


def test_matching_importers_by_uri(tmp_config: TemporaryConfiguration,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from papis.importer import get_matching_importers_by_uri

    importers = get_matching_importers_by_uri("this_is_not_an_uri")
    assert len(importers) == 0

    from papis.importer.arxiv import ArxivImporter

    importers = get_matching_importers_by_uri("https://arxiv.org/abs/1110.3658")
    assert len(importers) == 1
    assert isinstance(importers[0], ArxivImporter)

    from papis.downloaders.fallback import FallbackDownloader
    from papis.downloaders.usenix import USENIXDownloader
    from papis.importer.bibtex import BibTeXImporter

    # NOTE: the URL has some embedded BibTeX that we do not care to catch here
    monkeypatch.setattr(BibTeXImporter, "match",
                        lambda *args, **kwargs: None)

    importers = get_matching_importers_by_uri(
        "https://www.usenix.org/conference/nsdi22/presentation/goyal",
        include_downloaders=True)
    assert len(importers) == 2
    assert isinstance(importers[0], FallbackDownloader)
    assert isinstance(importers[1], USENIXDownloader)


def test_doi_importer_does_not_match_local_paths(
        tmp_config: TemporaryConfiguration) -> None:
    import os

    from papis.importer.doi import DOIImporter

    # NOTE: a space makes the doi.org handle URL invalid, which used to crash
    # the importer matching instead of skipping it (see #1201)
    path = os.path.join(tmp_config.tmpdir, "some presentation.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("this is not a doi\n")

    assert DOIImporter.match(path) is None


def test_matching_importers_by_doc(tmp_config: TemporaryConfiguration) -> None:
    from papis.importer import get_matching_importers_by_doc
    from papis.importer.doi import DOIImporter

    doc = {"doi": "10.1103/physrevb.89.140501"}
    importers = get_matching_importers_by_doc(doc)
    assert len(importers) == 1
    assert isinstance(importers[0], DOIImporter)
