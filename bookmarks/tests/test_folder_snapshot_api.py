from django.urls import reverse

from bookmarks.models import Bookmark, Folder
from bookmarks.tests.helpers import BookmarkFactoryMixin, LinkdingApiTestCase


class FolderSnapshotApiTestCase(BookmarkFactoryMixin, LinkdingApiTestCase):
    def setUp(self):
        self.user = self.get_or_create_test_user()
        self.url = reverse("linkding:folder-snapshot")

    def test_token_required_and_endpoint_is_read_only(self):
        self.get(self.url, 401)
        self.client.force_login(self.user)
        self.get(self.url, 401)
        self.client.credentials(HTTP_AUTHORIZATION="Token invalid")
        self.get(self.url, 401)
        self.authenticate()
        response = self.get(self.url)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(
            response.json(), {"version": 1, "folders": [], "bookmarks": []}
        )
        self.post(self.url, {}, 405)

    def test_complete_tree_and_bookmarks_beyond_the_regular_page_size(self):
        self.authenticate()
        work = Folder.objects.create(owner=self.user, name="工作")
        personal = Folder.objects.create(owner=self.user, name="个人")
        docs = Folder.objects.create(owner=self.user, name="文档", parent=work)
        empty = Folder.objects.create(owner=self.user, name="文档", parent=personal)
        deep = Folder.objects.create(owner=self.user, name="API", parent=docs)
        tags = [self.setup_tag(name="Work"), self.setup_tag(name="api")]
        filed = self.setup_bookmark(tags=tags, title="API docs", shared=True)
        Bookmark.objects.filter(pk=filed.id).update(folder=deep)
        unfiled = self.setup_numbered_bookmarks(101)
        self.setup_bookmark(is_archived=True)

        response = self.get(self.url).json()
        self.assertEqual(response["version"], 1)
        folders = {row["id"]: row for row in response["folders"]}
        self.assertEqual(
            folders,
            {
                work.id: {"id": work.id, "name": "工作", "parent_id": None},
                personal.id: {"id": personal.id, "name": "个人", "parent_id": None},
                docs.id: {"id": docs.id, "name": "文档", "parent_id": work.id},
                empty.id: {"id": empty.id, "name": "文档", "parent_id": personal.id},
                deep.id: {"id": deep.id, "name": "API", "parent_id": docs.id},
            },
        )
        bookmarks = {row["id"]: row for row in response["bookmarks"]}
        self.assertEqual(len(response["bookmarks"]), 102)
        self.assertEqual(set(bookmarks), {filed.id, *(item.id for item in unfiled)})
        self.assertEqual(
            bookmarks[filed.id],
            {
                "id": filed.id,
                "title": filed.title,
                "url": filed.url,
                "folder_id": deep.id,
                "tag_names": ["api", "Work"],
            },
        )
        for item in unfiled:
            self.assertIsNone(bookmarks[item.id]["folder_id"])
            self.assertEqual(bookmarks[item.id]["tag_names"], [])

    def test_archive_and_unarchive_preserve_assignment(self):
        self.authenticate()
        folder = Folder.objects.create(owner=self.user, name="Work")
        bookmark = self.setup_bookmark()
        Bookmark.objects.filter(pk=bookmark.id).update(folder=folder)
        self.post(
            reverse("linkding:bookmark-archive", args=[bookmark.id]),
            expected_status_code=204,
        )
        self.assertEqual(self.get(self.url).json()["bookmarks"], [])
        self.post(
            reverse("linkding:bookmark-unarchive", args=[bookmark.id]),
            expected_status_code=204,
        )
        self.assertEqual(
            self.get(self.url).json()["bookmarks"][0]["folder_id"], folder.id
        )

    def test_isolated_from_other_accounts_and_legacy_responses(self):
        self.authenticate()
        other = self.setup_user(enable_sharing=True, enable_public_sharing=True)
        foreign_folder = Folder.objects.create(owner=other, name="Other folder")
        foreign_bookmark = self.setup_bookmark(user=other, shared=True)
        Bookmark.objects.filter(pk=foreign_bookmark.id).update(folder=foreign_folder)
        my_folder = Folder.objects.create(owner=self.user, name="My folder")
        my_bookmark = self.setup_bookmark()
        Bookmark.objects.filter(pk=my_bookmark.id).update(folder=my_folder)

        response = self.get(self.url).json()
        self.assertEqual([row["id"] for row in response["folders"]], [my_folder.id])
        self.assertEqual([row["id"] for row in response["bookmarks"]], [my_bookmark.id])
        legacy = self.get(reverse("linkding:bookmark-list")).json()["results"]
        self.assertEqual([row["id"] for row in legacy], [my_bookmark.id])
        self.assertNotIn("folder_id", legacy[0])
        self.assertNotIn("folder", legacy[0])

        self.client.credentials(
            HTTP_AUTHORIZATION="Token " + self.setup_api_token(other).key
        )
        response = self.get(self.url).json()
        self.assertEqual(
            [row["id"] for row in response["folders"]], [foreign_folder.id]
        )
        self.assertEqual(
            [row["id"] for row in response["bookmarks"]], [foreign_bookmark.id]
        )
        self.client.credentials()
        shared = self.get(reverse("linkding:bookmark-shared")).json()["results"]
        self.assertEqual([row["id"] for row in shared], [foreign_bookmark.id])
        self.assertNotIn("folder_id", shared[0])
        self.assertNotIn("folder", shared[0])

    def test_does_not_disclose_foreign_references_in_inconsistent_data(self):
        self.authenticate()
        other = self.setup_user()
        foreign_folder = Folder.objects.create(owner=other, name="Other folder")
        foreign_tag = self.setup_tag(name="Other tag", user=other)
        my_folder = Folder.objects.create(
            owner=self.user, name="My folder", parent=foreign_folder
        )
        my_bookmark = self.setup_bookmark(tags=[foreign_tag])
        Bookmark.objects.filter(pk=my_bookmark.id).update(folder=foreign_folder)
        response = self.get(self.url).json()
        self.assertEqual(
            response["folders"],
            [{"id": my_folder.id, "name": "My folder", "parent_id": None}],
        )
        self.assertIsNone(response["bookmarks"][0]["folder_id"])
        self.assertEqual(response["bookmarks"][0]["tag_names"], [])
