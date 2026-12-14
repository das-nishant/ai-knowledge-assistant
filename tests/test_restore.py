from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from langchain_chroma import Chroma
from scripts.verify_restore import verify


class RestoreTests(TestCase):
    def test_restored_collection_and_file_must_match(self):
        with TemporaryDirectory() as folder:
            store = Chroma(persist_directory=folder)
            path = Path(folder) / "test.pdf"
            path.write_bytes(b"pdf")
            row = SimpleNamespace(id=1, filepath=str(path), file_size=3,
                                  vector_collection_id=str(store._collection.id))
            self.assertEqual(verify([row], folder), 1)
            path.write_bytes(b"p")
            with self.assertRaises(RuntimeError):
                verify([row], folder)
            path.write_bytes(b"pdf")
            row.vector_collection_id = "wrong"
            with self.assertRaises(RuntimeError):
                verify([row], folder)
