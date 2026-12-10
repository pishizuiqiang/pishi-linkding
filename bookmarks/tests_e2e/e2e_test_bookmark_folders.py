import re

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from bookmarks.models import Folder
from bookmarks.tests_e2e.helpers import LinkdingE2ETestCase


@override_settings(LD_DISABLE_BACKGROUND_TASKS=True)
class BookmarkFoldersE2ETestCase(LinkdingE2ETestCase):
    def test_create_nested_folder_and_file_a_tagged_bookmark(self):
        page = self.open(reverse("linkding:bookmarks.index"))
        page.get_by_role("link", name="Manage folders").click()
        page.get_by_role("button", name="New folder", exact=True).click()
        page.get_by_label("Name", exact=True).fill("Work")
        page.get_by_role("button", name="Save", exact=True).click()

        page.get_by_role("button", name="New subfolder in Work").click()
        page.get_by_label("Name", exact=True).fill("Database")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("link", name="Database", exact=True)).to_be_visible()

        page.get_by_role("link", name="Add bookmark").click()
        page.get_by_label("URL").fill("https://example.com/oracle")
        page.get_by_label("Folder", exact=True).select_option(label="Work / Database")
        page.get_by_label("Title", exact=True).fill("Oracle notes")
        page.locator('input[name="tag_string"]').fill("Oracle")
        page.get_by_role("button", name="Save", exact=True).click()

        page.locator(".folder-tree summary").press("Space")
        page.get_by_role("link", name="Database", exact=True).click()
        expect(page.get_by_role("heading", name="Database")).to_be_visible()
        expect(self.locate_bookmark("Oracle notes")).to_be_visible()
        expect(page.locator(".unselected-tags").get_by_text("Oracle")).to_be_visible()

    def test_manage_tree_modal_validation_and_collapse(self):
        page = self.open(reverse("linkding:folders.index"))
        page.get_by_role("button", name="New folder", exact=True).click()
        page.get_by_label("Name", exact=True).fill("Work")
        page.get_by_role("button", name="Save", exact=True).click()
        page.get_by_role("button", name="New subfolder in Work").click()
        page.get_by_label("Name", exact=True).fill("Database")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("link", name="Database", exact=True)).to_be_visible()
        page.get_by_role("button", name="Toggle Work").click()
        expect(page.get_by_role("link", name="Database", exact=True)).to_be_hidden()
        page.reload()
        expect(page.get_by_role("link", name="Database", exact=True)).to_be_hidden()
        page.get_by_role("button", name="Toggle Work").click()
        page.get_by_role("button", name="New subfolder in Work").click()
        page.get_by_label("Name", exact=True).fill("Database")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("already exists")
        page.get_by_role("button", name="Cancel", exact=True).click()
        page.get_by_role("button", name="Delete Work").click()
        page.get_by_role("button", name="Delete", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Only empty folders")
        page.keyboard.press("Escape")
        expect(page.get_by_role("button", name="Delete Work")).to_be_focused()

    def test_manage_folders_on_mobile(self):
        Folder.objects.create(owner=self.user, name="Work")
        page = self.open(reverse("linkding:folders.index"))
        page.set_viewport_size({"width": 375, "height": 812})
        page.get_by_role("button", name="Rename Work").click()
        page.get_by_label("Name", exact=True).fill("Office")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("link", name="Office", exact=True)).to_be_visible()
        page.get_by_role("button", name="Delete Office").click()
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(page.get_by_role("link", name="Office", exact=True)).to_be_visible()

    def test_parent_folder_aggregation_and_bulk_confirmation(self):
        root = Folder.objects.create(owner=self.user, name="Work")
        child = Folder.objects.create(owner=self.user, parent=root, name="Database")
        grandchild = Folder.objects.create(owner=self.user, parent=child, name="OracleDB")
        other = Folder.objects.create(owner=self.user, name="Personal")
        in_child = self.setup_bookmark(title="Nested folder bookmark", user=self.user)
        in_child.folder = grandchild
        in_child.save(update_fields=["folder"])
        elsewhere = self.setup_bookmark(title="Other folder bookmark", user=self.user)
        elsewhere.folder = other
        elsewhere.save(update_fields=["folder"])
        page = self.open(reverse("linkding:bookmarks.index") + f"?folder={root.pk}")
        expect(self.locate_bookmark("Nested folder bookmark")).to_be_visible()
        expect(self.locate_bookmark("Other folder bookmark")).to_have_count(0)
        path = self.locate_bookmark("Nested folder bookmark").locator(".folder-path a")
        expect(path).to_have_text("Database / OracleDB")
        self.locate_bulk_edit_toggle().click()
        self.locate_bulk_edit_select_all().click()
        self.locate_bulk_edit_select_across().click()
        self.locate_bulk_edit_bar().get_by_text("Execute").click()
        dialog = self.locate_confirm_dialog()
        expect(dialog).to_contain_text("may include bookmarks in subfolders")
        dialog.get_by_text("Cancel").click()
        expect(self.locate_bookmark("Nested folder bookmark")).to_be_visible()
        path.click()
        expect(page).to_have_url(re.compile(rf"/bookmarks\?folder={grandchild.pk}$"))
        expect(self.locate_bookmark("Nested folder bookmark").locator(".folder-path")).to_have_count(0)

    def test_select_directory_from_mobile_filter_drawer(self):
        folder = Folder.objects.create(owner=self.user, name="Work")
        in_folder = self.setup_bookmark(title="Filed bookmark")
        in_folder.folder = folder
        in_folder.save(update_fields=["folder"])
        self.setup_bookmark(title="Unfiled bookmark")

        page = self.open(reverse("linkding:bookmarks.index"))
        page.set_viewport_size({"width": 375, "height": 812})
        page.get_by_role("button", name="Filters").click()
        drawer = page.locator("ld-filter-drawer")
        drawer.get_by_role("link", name="Work", exact=True).click()

        expect(page.get_by_role("heading", name="Work", exact=True)).to_be_visible()
        expect(self.locate_bookmark("Filed bookmark")).to_be_visible()
        expect(self.locate_bookmark("Unfiled bookmark")).to_have_count(0)
