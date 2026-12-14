from urllib.parse import parse_qs, urlencode, urlsplit

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from bookmarks.models import Bookmark, Folder, User
from bookmarks.tests.helpers import BookmarkFactoryMixin, BookmarkListTestMixin


class FolderNavigationTestCase(BookmarkFactoryMixin, BookmarkListTestMixin, TestCase):
    def setUp(self):
        self.user = self.get_or_create_test_user()
        self.client.force_login(self.user)
        self.index = reverse("linkding:bookmarks.index")
        self.action = reverse("linkding:bookmarks.index.action")
        self.root = Folder.objects.create(owner=self.user, name="Work")
        self.child = Folder.objects.create(
            owner=self.user, parent=self.root, name="Database"
        )
        self.grandchild = Folder.objects.create(
            owner=self.user, parent=self.child, name="OracleDB"
        )
        self.other = Folder.objects.create(owner=self.user, name="Personal")
        tag = self.setup_tag(name="Oracle")
        self.root_bookmark = self.add_bookmark("Root bookmark", self.root, [tag])
        self.child_bookmark = self.add_bookmark("Child bookmark", self.child, [tag])
        self.grandchild_bookmark = self.add_bookmark(
            "Grandchild bookmark", self.grandchild, [tag]
        )
        self.other_bookmark = self.add_bookmark("Other bookmark", self.other, [tag])
        self.unfiled_bookmark = self.add_bookmark("Unfiled bookmark", None, [tag])
        self.root_misc = self.add_bookmark("Untagged bookmark", self.root, [])

    def add_bookmark(self, title, folder, tags):
        bookmark = self.setup_bookmark(title=title, tags=tags, unread=True)
        Bookmark.objects.filter(pk=bookmark.pk).update(folder=folder)
        return bookmark

    def test_descendants_and_unfiled_are_distinct_scopes(self):
        response = self.client.get(self.index, {"folder": self.root.pk, "q": "#Oracle"})
        self.assertVisibleBookmarks(
            response, [self.root_bookmark, self.child_bookmark, self.grandchild_bookmark]
        )
        self.assertInvisibleBookmarks(
            response, [self.other_bookmark, self.unfiled_bookmark, self.root_misc]
        )
        response = self.client.get(self.index, {"folder": "unfiled"})
        self.assertVisibleBookmarks(response, [self.unfiled_bookmark])
        self.assertInvisibleBookmarks(
            response, [self.root_bookmark, self.child_bookmark]
        )

        response = self.client.get(self.index, {"q": "#Oracle"})
        self.assertVisibleBookmarks(
            response,
            [
                self.root_bookmark,
                self.child_bookmark,
                self.grandchild_bookmark,
                self.other_bookmark,
                self.unfiled_bookmark,
            ],
        )

    def test_relative_folder_paths_and_filter_preserving_links(self):
        response = self.client.get(self.index, {"folder": self.root.pk, "q": "#Oracle"})
        soup = self.make_soup(response.content.decode())
        def path_for(bookmark):
            return soup.select_one(f'li[data-bookmark-id="{bookmark.pk}"] .folder-path')

        self.assertIsNone(path_for(self.root_bookmark))
        self.assertEqual(path_for(self.child_bookmark).get_text(strip=True), "Database")
        path = path_for(self.grandchild_bookmark)
        self.assertEqual(path.get_text(strip=True), "Database / OracleDB")
        params = parse_qs(urlsplit(path.a["href"]).query)
        self.assertEqual(params["folder"], [str(self.grandchild.pk)])
        self.assertEqual(params["q"], ["#Oracle"])
        self.assertNotIn("page", params)
        destination = self.client.get(path.a["href"])
        self.assertVisibleBookmarks(destination, [self.grandchild_bookmark])
        self.assertInvisibleBookmarks(destination, [self.child_bookmark, self.root_bookmark])

        response = self.client.get(self.index)
        soup = self.make_soup(response.content.decode())
        child_path = soup.select_one(f'li[data-bookmark-id="{self.grandchild_bookmark.pk}"] .folder-path')
        self.assertEqual(child_path.get_text(strip=True), "Work / Database / OracleDB")
        unfiled = soup.select_one(f'li[data-bookmark-id="{self.unfiled_bookmark.pk}"] .folder-path')
        self.assertEqual(unfiled.get_text(strip=True), "Unfiled")
        self.assertIsNone(unfiled.a)

        response = self.client.get(self.index, {"folder": self.child.pk})
        soup = self.make_soup(response.content.decode())
        self.assertIsNone(soup.select_one(f'li[data-bookmark-id="{self.child_bookmark.pk}"] .folder-path'))
        child_path = soup.select_one(f'li[data-bookmark-id="{self.grandchild_bookmark.pk}"] .folder-path')
        self.assertEqual(child_path.get_text(strip=True), "OracleDB")

    def test_bulk_confirmation_and_selected_ids_are_scoped(self):
        response = self.client.get(self.index, {"folder": self.root.pk, "q": "#Oracle"})
        self.assertContains(response, "This action may include bookmarks in subfolders")
        response = self.client.post(
            f"{self.action}?{urlencode({'folder': self.root.pk, 'q': '#Oracle'})}",
            {"bulk_execute": "", "bulk_action": "bulk_read", "bookmark_id": [
                str(self.child_bookmark.pk), str(self.other_bookmark.pk), str(self.root_misc.pk), "invalid"
            ]},
        )
        self.assertEqual(response.status_code, 302)
        self.child_bookmark.refresh_from_db()
        self.other_bookmark.refresh_from_db()
        self.root_misc.refresh_from_db()
        self.assertFalse(self.child_bookmark.unread)
        self.assertTrue(self.other_bookmark.unread)
        self.assertTrue(self.root_misc.unread)
        response = self.client.get(self.index, {"folder": self.grandchild.pk})
        self.assertNotContains(response, "This action may include bookmarks in subfolders")

    def test_unfiled_selection_is_scoped_again_when_submitted(self):
        filters = {"folder": "unfiled", "q": "#Oracle"}
        url = f"{self.action}?{urlencode(filters)}"
        moved = self.add_bookmark("Moved", None, self.unfiled_bookmark.tags.all())
        untagged = self.add_bookmark("No tag", None, [])
        archived = self.setup_bookmark(
            tags=self.unfiled_bookmark.tags.all(), unread=True, is_archived=True
        )
        other = self.setup_user()
        foreign = self.setup_bookmark(
            user=other, tags=[self.setup_tag(user=other, name="Oracle")], unread=True
        )
        self.assertVisibleBookmarks(
            self.client.get(self.index, filters), [moved, self.unfiled_bookmark]
        )
        Bookmark.objects.filter(pk=moved.pk).update(folder=self.child)

        excluded = [moved.pk, untagged.pk, archived.pk, foreign.pk, "invalid"]
        data = {"bulk_execute": "", "bulk_action": "bulk_read"}
        for allowed in ([], [self.unfiled_bookmark.pk]):
            with self.subTest(allowed=allowed):
                response = self.client.post(
                    url, {**data, "bookmark_id": excluded + allowed}
                )
                self.assertEqual(response.status_code, 302)
                self.assertCountEqual(
                    Bookmark.objects.filter(unread=False).values_list("pk", flat=True),
                    allowed,
                )

    def test_folder_is_preserved_by_tags_pagination_and_preferences(self):
        self.user.profile.items_per_page = 1
        self.user.profile.save()
        response = self.client.get(self.index, {"folder": self.root.pk})
        soup = self.make_soup(response.content.decode())
        self.assertEqual(
            soup.select_one("#search [name=folder]")["value"], str(self.root.pk)
        )
        tag_link = soup.select_one(".unselected-tags a")
        self.assertIn(f"folder={self.root.pk}", tag_link["href"])
        page_link = soup.select_one("a[href*='page=2']")
        self.assertIn(f"folder={self.root.pk}", page_link["href"])
        response = self.client.get(page_link["href"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.make_soup(response.content.decode()).select("ul.bookmark-list > li")), 1)
        self.assertInvisibleBookmarks(response, [self.other_bookmark, self.unfiled_bookmark])

        response = self.client.post(
            self.index, {"folder": self.root.pk, "sort": "title_asc", "apply": ""}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"folder={self.root.pk}", response["Location"])
        self.assertIn("sort=title_asc", response["Location"])

    def test_bulk_across_and_its_turbo_response_use_same_folder_filter(self):
        query = urlencode({"folder": self.root.pk, "q": "#Oracle"})
        response = self.client.post(
            f"{self.action}?{query}",
            {
                "bulk_execute": "",
                "bulk_select_across": "on",
                "bulk_action": "bulk_read",
            },
            HTTP_ACCEPT="text/vnd.turbo-stream.html",
        )
        self.assertContains(response, 'target="bookmark-list-container"')
        self.assertContains(response, self.root_bookmark.title)
        self.assertContains(response, self.child_bookmark.title)
        for bookmark in (self.root_bookmark, self.child_bookmark, self.grandchild_bookmark):
            bookmark.refresh_from_db()
            self.assertFalse(bookmark.unread)
        for bookmark in (
            self.root_misc,
            self.other_bookmark,
            self.unfiled_bookmark,
        ):
            bookmark.refresh_from_db()
            self.assertTrue(bookmark.unread)

    def test_invalid_or_other_users_folders_cannot_broaden_bulk_scope(self):
        other_user = User.objects.create_user("other")
        private = Folder.objects.create(owner=other_user, name="Private folder")
        for value in (private.pk, -1, "oops", "", "1" * 100):
            self.assertEqual(
                self.client.get(self.index, {"folder": value}).status_code, 404
            )
            response = self.client.post(
                f"{self.action}?{urlencode({'folder': value})}",
                {
                    "bulk_execute": "",
                    "bulk_select_across": "on",
                    "bulk_action": "bulk_read",
                },
            )
            self.assertEqual(response.status_code, 404)
        self.assertEqual(
            Bookmark.objects.filter(owner=self.user, unread=True).count(), 6
        )

    def test_folder_queries_do_not_grow_per_bookmark_or_level(self):
        # Warm up lazy global settings before comparing steady-state requests.
        self.client.get(self.index, {"folder": self.root.pk})
        with CaptureQueriesContext(connection) as first:
            response = self.client.get(self.index, {"folder": self.root.pk})
            self.assertEqual(response.status_code, 200)
        parent = self.grandchild
        for i in range(5):
            parent = Folder.objects.create(owner=self.user, parent=parent, name=f"Level {i}")
            self.add_bookmark(f"Deep bookmark {i}", parent, [])
        with CaptureQueriesContext(connection) as second:
            response = self.client.get(self.index, {"folder": self.root.pk})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(len(first), len(second))

    def test_api_and_shared_view_keep_original_scope_and_hide_folders(self):
        self.user.profile.enable_sharing = True
        self.user.profile.enable_public_sharing = True
        self.user.profile.save()
        Bookmark.objects.filter(pk=self.child_bookmark.pk).update(shared=True)

        api = APIClient()
        api.force_authenticate(self.user)
        response = api.get(reverse("linkding:bookmark-list"), {"folder": self.root.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 6)
        self.assertTrue(
            all("folder" not in item for item in response.json()["results"])
        )

        self.client.logout()
        response = self.client.get(
            reverse("linkding:bookmarks.shared"), {"folder": self.root.pk}
        )
        self.assertVisibleBookmarks(response, [self.child_bookmark])
        self.assertNotContains(response, "Manage folders")
        self.assertNotContains(response, self.child.name)
        self.assertNotContains(response, 'class="folder-path"')
