from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import RestrictedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from bookmarks.models import Bookmark, Folder, User
from bookmarks.tests.helpers import BookmarkFactoryMixin


class FolderModelTestCase(BookmarkFactoryMixin, TestCase):
    def setUp(self):
        self.user = self.get_or_create_test_user()
        self.root = Folder.objects.create(owner=self.user, name="Work")

    def test_same_name_is_unique_per_owner_and_parent(self):
        child = Folder.objects.create(owner=self.user, parent=self.root, name="Docs")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Folder.objects.create(owner=self.user, name=self.root.name)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Folder.objects.create(owner=self.user, parent=self.root, name=child.name)

        other_user = User.objects.create_user("another")
        Folder.objects.create(owner=other_user, name=self.root.name)
        other_root = Folder.objects.create(owner=self.user, name="Personal")
        Folder.objects.create(owner=self.user, parent=other_root, name=child.name)

    def test_folder_with_children_or_archived_bookmarks_cannot_be_deleted(self):
        child = Folder.objects.create(owner=self.user, parent=self.root, name="Docs")
        bookmark = self.setup_bookmark(user=self.user, is_archived=True)
        bookmark.folder = child
        bookmark.save(update_fields=["folder"])

        with self.assertRaises(RestrictedError):
            self.root.delete()
        with self.assertRaises(RestrictedError):
            child.delete()
        self.assertEqual(Bookmark.objects.get(pk=bookmark.pk).folder_id, child.pk)

    def test_deleting_owner_also_cleans_up_folders_and_bookmarks(self):
        child = Folder.objects.create(owner=self.user, parent=self.root, name="Docs")
        bookmark = self.setup_bookmark(user=self.user)
        bookmark.folder = child
        bookmark.save(update_fields=["folder"])

        self.user.delete()

        self.assertFalse(Folder.objects.exists())
        self.assertFalse(Bookmark.objects.exists())


class FolderMigrationTestCase(TransactionTestCase):
    previous = ("bookmarks", "0054_bookmarkbundle_filter_shared_and_more")
    current = ("bookmarks", "0055_bookmark_folders")

    @staticmethod
    def migrate(target):
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        return executor.loader.project_state([target]).apps

    def test_upgrade_keeps_existing_bookmarks_and_tags(self):
        self.addCleanup(self.migrate, self.current)
        old = self.migrate(self.previous)
        user = old.get_model("auth", "User").objects.create(username="existing")
        now = timezone.now()
        tag = old.get_model("bookmarks", "Tag").objects.create(
            owner_id=user.pk, name="Oracle", date_added=now
        )
        old_bookmarks = old.get_model("bookmarks", "Bookmark").objects
        for archived in (False, True):
            bookmark = old_bookmarks.create(
                owner_id=user.pk,
                date_added=now,
                date_modified=now,
                url=f"https://example.com/{archived}",
                is_archived=archived,
            )
            bookmark.tags.add(tag)

        new = self.migrate(self.current)

        bookmarks = new.get_model("bookmarks", "Bookmark").objects.order_by("pk")
        self.assertEqual(
            list(bookmarks.values_list("folder_id", flat=True)), [None, None]
        )
        self.assertEqual(
            list(bookmarks.values_list("is_archived", "tags__name")),
            [(False, "Oracle"), (True, "Oracle")],
        )
