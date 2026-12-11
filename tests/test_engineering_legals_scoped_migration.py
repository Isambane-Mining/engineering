import unittest
import os

from pathlib import Path
from tempfile import TemporaryDirectory

from engineering.patches.engineering_legals_migration.engineering_legals_privacy_migration import (
    _move_without_copy,
)


class TestScopedPhysicalMigration(unittest.TestCase):

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        root = Path(temp.name)

        self.source = root / "public.txt"
        self.destination = root / "private.txt"

        self.source.write_bytes(b"Historical attachment")

        self.callbacks = []

    def move(self):
        _move_without_copy(
            self.source,
            self.destination,
            self.callbacks.append,
        )

    def test_move_preserves_physical_inode(self):
        inode = self.source.stat().st_ino

        self.move()

        self.assertFalse(self.source.exists())
        self.assertEqual(
            self.destination.stat().st_ino, inode
        )
        self.assertEqual(
            self.destination.read_bytes(),
            b"Historical attachment",
        )
        self.assertEqual(
            self.destination.stat().st_nlink, 1
        )

    def test_rollback_restores_original_file(self):
        self.move()

        self.callbacks[0]()

        self.assertFalse(self.destination.exists())
        self.assertEqual(
            self.source.read_bytes(),
            b"Historical attachment",
        )

    def test_existing_destination_is_not_overwritten(self):
        self.destination.write_bytes(b"Existing private file")

        with self.assertRaises(FileExistsError):
            self.move()

        self.callbacks[0]()

        self.assertEqual(
            self.destination.read_bytes(),
            b"Existing private file",
        )
        self.assertTrue(self.source.exists())

    def test_existing_hardlink_is_rejected(self):
        other = self.source.parent / "other.txt"

        os.link(self.source, other)

        with self.assertRaises(ValueError):
            self.move()

        self.assertTrue(self.source.exists())
        self.assertTrue(other.exists())
        self.assertFalse(self.destination.exists())

    def test_rollback_does_not_overwrite_new_file(self):
        self.move()

        self.source.write_bytes(b"New unrelated file")

        with self.assertRaises(RuntimeError):
            self.callbacks[0]()

        self.assertEqual(
            self.source.read_bytes(),
            b"New unrelated file",
        )
        self.assertEqual(
            self.destination.read_bytes(),
            b"Historical attachment",
        )

    def test_symbolic_link_source_is_rejected(self):
        other = self.source.parent / "other.txt"

        self.source.rename(other)
        self.source.symlink_to(other)

        with self.assertRaises(ValueError):
            self.move()

        self.assertTrue(other.exists())
        self.assertFalse(self.destination.exists())
