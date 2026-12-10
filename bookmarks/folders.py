from dataclasses import dataclass, field

from bookmarks.models import Folder, User


@dataclass
class FolderNode:
    folder: Folder
    children: list["FolderNode"] = field(default_factory=list)


class FolderTree:
    def __init__(self, owner: User):
        self.owner_id = owner.pk
        folders = Folder.objects.filter(owner=owner).order_by("name", "pk")
        self.nodes = {folder.pk: FolderNode(folder) for folder in folders}
        self.roots = []
        for node in self.nodes.values():
            parent = self.nodes.get(node.folder.parent_id)
            if parent is None:
                self.roots.append(node)
            else:
                parent.children.append(node)

    def descendant_ids(self, folder_id: int):
        """Return the folder and all descendants without per-level queries."""
        root = self.nodes.get(folder_id)
        if root is None:
            return []
        pending = [root]
        visited = set()
        while pending:
            node = pending.pop()
            if node.folder.pk in visited:
                continue
            visited.add(node.folder.pk)
            pending.extend(node.children)
        return list(visited)

    def relative_path(self, folder_id: int, ancestor_id: int | None = None):
        """Build a path from cached nodes, excluding the selected ancestor."""
        names = []
        seen = set()
        node = self.nodes.get(folder_id)
        while node is not None and node.folder.pk != ancestor_id:
            if node.folder.pk in seen:
                return None
            seen.add(node.folder.pk)
            names.append(node.folder.name)
            node = self.nodes.get(node.folder.parent_id)
        if ancestor_id is not None and node is None:
            return None
        return " / ".join(reversed(names))

    def paths(self):
        pending = [(root, root.folder.name) for root in reversed(self.roots)]
        while pending:
            node, path = pending.pop()
            yield node.folder.pk, path
            pending.extend(
                (child, f"{path} / {child.folder.name}")
                for child in reversed(node.children)
            )


def folder_tree_for_search(owner: User, search):
    """Reuse the user's tree across list, tag and navigation queries."""
    tree = getattr(search, "_folder_tree", None)
    if tree is None or tree.owner_id != owner.pk:
        tree = FolderTree(owner)
        search._folder_tree = tree
    return tree
