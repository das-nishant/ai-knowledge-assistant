import tempfile
import unittest
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.core.security import hash_password, verify_password
from app.rag.loader import load_pdf


class DependencyTests(unittest.TestCase):
    def test_blank_page_does_not_shift_extracted_text(self):
        writer = PdfWriter()
        writer.add_blank_page(200, 200)
        page = writer.add_blank_page(200, 200)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 100 Td (Second page) Tj ET")
        page[NameObject("/Contents")] = stream
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.pdf"
            writer.write(path)
            pages = load_pdf(str(path))
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].page_content, "")
        self.assertIn("Second page", pages[1].page_content)
        self.assertEqual(pages[1].metadata["page"], 1)

    def test_existing_bcrypt_and_new_argon2_hashes(self):
        # Synthetic fixture generated with the previous Passlib configuration.
        legacy = "$2b$12$LaHrrpwUXNnZNbGG/DXJzuRg4eAvP9icyLQNl7kXV73UNHtWFbk/6"
        self.assertTrue(verify_password("test-only-example", legacy))
        self.assertFalse(verify_password("wrong", legacy))
        self.assertTrue(verify_password("café-example", hash_password("café-example")))

    def test_full_utf8_password_is_preserved(self):
        prefix = "é" * 36
        encoded = hash_password(prefix + "one")
        self.assertTrue(encoded.startswith("$argon2id$"))
        self.assertTrue(verify_password(prefix + "one", encoded))
        self.assertFalse(verify_password(prefix + "two", encoded))
        self.assertFalse(verify_password("example", "invalid-hash"))
