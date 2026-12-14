from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

from papis.importer import Importer


class BibTeXImporter(Importer):
    """
    Importer that parses BibTeX files or strings.

    Here, `uri` can either be a BibTeX string, local BibTeX file or a remote URL
    (with a HTTP or HTTPS protocol).
    """

    def __init__(self, uri: str) -> None:
        super().__init__(name="bibtex", uri=uri)
        self._local_export = os.path.isfile(uri)

    @classmethod
    def match(cls, uri: str) -> BibTeXImporter | None:
        from papis.downloaders import download_document
        from papis.paths import is_remote_file

        # NOTE: we have no particular way of knowing if a remote file is a BibTeX
        # file, so we just download it and try to parse it.
        remote = is_remote_file(uri)
        if remote:
            filename = download_document(uri, expected_document_extension="bib")
            if filename is None:
                return None
        else:
            filename = uri

        from papis.bibtex import bibtex_to_dict

        # FIXME: we should give the result to the importer if it worked, so that
        # we don't parse it twice. Not a big speed win in most cases, but still..
        try:
            result = bibtex_to_dict(filename)
        except Exception:
            return None

        if not result:
            return None

        importer = cls(filename)
        # A downloaded bibliography must not access files beside the download.
        if remote:
            importer._local_export = False
        return importer

    def fetch_data(self) -> None:
        self.logger.info("Reading input file or string: '%s'.", self.uri)

        from papis.downloaders import download_document
        from papis.paths import is_remote_file

        if is_remote_file(self.uri):
            filename = download_document(self.uri, expected_document_extension="bib")
        else:
            filename = self.uri

        from papis.bibtex import bibtex_to_dict

        try:
            bib_data = bibtex_to_dict(filename) if filename is not None else []
        except Exception as exc:
            self.logger.error("Error reading BibTeX file or string: '%s'.",
                              self.uri, exc_info=exc)
            return

        if not bib_data:
            self.logger.warning(
                "Failed parsing the following file or string: '%s'.", self.uri)
            return

        if len(bib_data) > 1:
            self.logger.warning(
                "The BibTeX file contains %d entries. Picking the first one!",
                len(bib_data))

        self.ctx.data = bib_data[0]

    def fetch_files(self) -> None:
        """Collect attachments relative to a local BibTeX export."""
        field = self.ctx.data.get("file")
        if not self._local_export or not isinstance(field, str):
            return

        root = Path(self.uri).resolve().parent
        for raw_entry in field.split(";"):
            # Only accept a plain path or an unambiguous Zotero triple.
            # Guessing at extra colons can redirect --move to another file.
            entry = raw_entry.strip()
            if PureWindowsPath(entry).drive:
                continue
            parts = entry.split(":")
            if len(parts) not in {1, 3}:
                continue
            path = (parts[1] if len(parts) == 3 else entry).strip()
            relative = Path(path)
            if not path or relative.anchor or ".." in relative.parts:
                continue

            # Never pass a symlink target to the code that removes originals.
            attachment = root / relative
            try:
                if attachment.resolve(strict=True) != attachment:
                    continue
            except (OSError, RuntimeError, ValueError):
                continue

            if attachment.is_file() and str(attachment) not in self.ctx.files:
                self.ctx.files.append(str(attachment))
