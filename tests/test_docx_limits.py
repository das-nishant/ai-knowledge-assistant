from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from app.rag import loader


class DocxLimits(TestCase):
    def test_body_size_checked_before_extraction(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "notes.docx"
            with ZipFile(path, "w", ZIP_DEFLATED) as archive:
                archive.writestr("word/document.xml", b" " * 1025)
            with patch.object(loader, "_DOCX_XML_LIMIT", 1024), patch.object(ZipFile, "open") as read:
                with self.assertRaisesRegex(ValueError, "too large"):
                    loader.load_document(str(path))
                read.assert_not_called()
