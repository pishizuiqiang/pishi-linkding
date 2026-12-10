from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from bookmarks.models import Bookmark, Folder, User
from bookmarks.services.bookmarks import archive_bookmark, unarchive_bookmark
from bookmarks.tests.helpers import BookmarkFactoryMixin


class FolderManagementTestCase(BookmarkFactoryMixin, TestCase):
    def setUp(self):
        self.user = self.get_or_create_test_user()
        self.client.force_login(self.user)
        self.root = Folder.objects.create(owner=self.user, name="Work")
        self.other_user = User.objects.create_user("other")
        self.private_folder = Folder.objects.create(
            owner=self.other_user, name="Private folder"
        )
        self.index = reverse("linkding:folders.index")
        self.new = reverse("linkding:folders.new")

    def test_create_child_and_rename(self):
        response = self.client.post(
            self.new, {"name": "   Database   ", "parent": self.root.pk}
        )
        self.assertRedirects(response, self.index)
        child = Folder.objects.get(owner=self.user, parent=self.root, name="Database")
        response = self.client.get(self.index)
        self.assertContains(response, f'data-folder-children="{self.root.pk}"')
        self.assertContains(response, ">Database</a>")

        response = self.client.post(
            reverse("linkding:folders.edit", args=[child.pk]),
            {"name": "Oracle", "parent": self.private_folder.pk},
        )
        self.assertRedirects(response, self.index)
        child.refresh_from_db()
        self.assertEqual(child.parent_id, self.root.pk)
        self.assertEqual(child.name, "Oracle")

    def test_tree_and_modal_requests(self):
        child = Folder.objects.create(owner=self.user, parent=self.root, name="Child")
        response = self.client.get(self.index)
        self.assertContains(response, f'data-folder-children="{self.root.pk}"')
        self.assertContains(response, "New subfolder in Work")
        self.assertContains(response, "Rename Child")
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        response = self.client.post(self.new, {"name": "Nested", "parent": child.pk}, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Folder.objects.filter(pk=response.json()["id"], parent=child).exists())
        response = self.client.post(self.new, {"name": " Child ", "parent": self.root.pk}, **headers)
        self.assertEqual(response.status_code, 422)
        self.assertTrue(response.json()["errors"])
        response = self.client.post(reverse("linkding:folders.delete", args=[self.root.pk]), **headers)
        self.assertEqual(response.status_code, 422)
        self.assertIn("Only empty folders", response.json()["errors"][0])
        self.assertTrue(Folder.objects.filter(pk=self.root.pk).exists())
        response = self.client.post(reverse("linkding:folders.edit", args=[self.private_folder.pk]), {"name": "Hidden"}, **headers)
        self.assertEqual(response.status_code, 404)

    def test_duplicate_trimmed_name_returns_validation_error(self):
        response = self.client.post(self.new, {"name": " Work "})
        self.assertContains(response, "already exists", status_code=422)
        self.assertEqual(Folder.objects.filter(owner=self.user).count(), 1)

    def test_cross_user_folders_are_hidden_and_rejected(self):
        self.assertNotContains(self.client.get(self.index), self.private_folder.name)
        response = self.client.post(
            self.new, {"name": "Child", "parent": self.private_folder.pk}
        )
        self.assertEqual(response.status_code, 422)
        for action in ("edit", "delete"):
            response = self.client.post(
                reverse(f"linkding:folders.{action}", args=[self.private_folder.pk]),
                {"name": "Changed"},
            )
            self.assertEqual(response.status_code, 404)
        self.private_folder.refresh_from_db()
        self.assertEqual(self.private_folder.name, "Private folder")

    def test_only_empty_folders_can_be_deleted(self):
        bookmark = self.setup_bookmark(user=self.user, is_archived=True)
        bookmark.folder = self.root
        bookmark.save(update_fields=["folder"])
        url = reverse("linkding:folders.delete", args=[self.root.pk])

        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url, follow=True)
        self.assertContains(response, "Only empty folders can be deleted.")
        bookmark.refresh_from_db()
        self.assertEqual(bookmark.folder_id, self.root.pk)

        bookmark.folder = None
        bookmark.save(update_fields=["folder"])
        self.assertRedirects(self.client.post(url), self.index)
        self.assertFalse(Folder.objects.filter(pk=self.root.pk).exists())


@override_settings(LD_DISABLE_BACKGROUND_TASKS=True)
class FolderAssignmentTestCase(BookmarkFactoryMixin, TestCase):
    def setUp(self):
        self.user = self.get_or_create_test_user()
        self.client.force_login(self.user)
        self.root = Folder.objects.create(owner=self.user, name="Work")
        self.child = Folder.objects.create(
            owner=self.user, parent=self.root, name="Database"
        )
        self.new = reverse("linkding:bookmarks.new")
        self.data = {"url": "https://example.com/oracle", "tag_string": "Oracle"}

    def test_create_move_and_clear_folder_without_changing_tags(self):
        self.assertContains(self.client.get(self.new), "Work / Database")
        response = self.client.post(self.new, {**self.data, "folder": self.root.pk})
        self.assertEqual(response.status_code, 302)
        bookmark = Bookmark.objects.get(owner=self.user, url=self.data["url"])
        self.assertEqual(bookmark.folder_id, self.root.pk)
        edit = reverse("linkding:bookmarks.edit", args=[bookmark.pk])

        response = self.client.post(edit, {**self.data, "folder": self.child.pk})
        self.assertEqual(response.status_code, 302)
        bookmark.refresh_from_db()
        self.assertEqual(bookmark.folder_id, self.child.pk)

        response = self.client.post(edit, {**self.data, "folder": ""})
        self.assertEqual(response.status_code, 302)
        bookmark.refresh_from_db()
        self.assertIsNone(bookmark.folder_id)
        self.assertEqual(bookmark.tag_names, ["Oracle"])

    def test_legacy_edit_and_repeated_web_or_api_save_preserve_folder(self):
        self.client.post(self.new, {**self.data, "folder": self.child.pk})
        bookmark = Bookmark.objects.get(owner=self.user, url=self.data["url"])
        edit = reverse("linkding:bookmarks.edit", args=[bookmark.pk])
        self.assertEqual(self.client.post(edit, self.data).status_code, 302)
        self.assertEqual(
            self.client.post(self.new, {**self.data, "folder": ""}).status_code, 302
        )

        api = APIClient()
        api.force_authenticate(self.user)
        response = api.post(
            reverse("linkding:bookmark-list") + "?disable_scraping",
            {"url": self.data["url"], "title": "Updated from the API"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("folder", response.json())
        bookmark.refresh_from_db()
        self.assertEqual(bookmark.folder_id, self.child.pk)
        self.assertEqual(bookmark.title, "Updated from the API")

    def test_repeated_web_save_can_change_folder_when_selected(self):
        self.client.post(self.new, {**self.data, "folder": self.root.pk})
        response = self.client.post(self.new, {**self.data, "folder": self.child.pk})
        self.assertEqual(response.status_code, 302)
        bookmark = Bookmark.objects.get(owner=self.user, url=self.data["url"])
        self.assertEqual(bookmark.folder_id, self.child.pk)

    def test_bookmark_cannot_be_assigned_to_another_users_folder(self):
        other_user = User.objects.create_user("other")
        other_folder = Folder.objects.create(owner=other_user, name="Private folder")

        response = self.client.post(self.new, {**self.data, "folder": other_folder.pk})

        self.assertEqual(response.status_code, 422)
        self.assertFalse(Bookmark.objects.exists())

    def test_archive_and_restore_preserve_folder_even_with_stale_bookmark(self):
        bookmark = self.setup_bookmark(user=self.user)
        Bookmark.objects.filter(pk=bookmark.pk).update(folder=self.child)

        archive_bookmark(bookmark)
        unarchive_bookmark(bookmark)
        bookmark.refresh_from_db()

        self.assertEqual(bookmark.folder_id, self.child.pk)
        self.assertFalse(bookmark.is_archived)
