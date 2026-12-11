from django.db.models import Case, CharField, Value, When
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from bookmarks.api.auth import LinkdingTokenAuthentication
from bookmarks.models import Bookmark, Folder


@api_view(["GET"])
@authentication_classes([LinkdingTokenAuthentication])
@permission_classes([IsAuthenticated])
def folder_snapshot(request):
    user = request.user
    # Fetch both record types and tags in one SELECT so concurrent writes cannot
    # make the directory tree and its assignments disagree across reads.
    folders = (
        Folder.objects.filter(owner=user)
        .order_by()
        .values_list(
            Value(0), "id", "parent_id", "name", Value(""), Value(None, CharField())
        )
    )
    bookmarks = (
        Bookmark.objects.filter(owner=user, is_archived=False)
        .order_by()
        .values_list(
            Value(1),
            "id",
            "folder_id",
            "title",
            "url",
            Case(When(tags__owner=user, then="tags__name"), output_field=CharField()),
        )
    )

    folder_rows = {}
    bookmark_rows = {}
    for kind, pk, related_id, title, url, tag in folders.union(
        bookmarks, all=True
    ).iterator():
        if kind == 0:
            folder_rows[pk] = {"id": pk, "name": title, "parent_id": related_id}
        else:
            bookmark = bookmark_rows.setdefault(
                pk,
                {
                    "id": pk,
                    "title": title,
                    "url": url,
                    "folder_id": related_id,
                    "tag_names": [],
                },
            )
            if tag is not None:
                bookmark["tag_names"].append(tag)

    # Do not disclose foreign IDs if inconsistent ownership already exists in
    # the database (the foreign key itself does not enforce matching owners).
    for folder in folder_rows.values():
        if folder["parent_id"] not in folder_rows:
            folder["parent_id"] = None
    for bookmark in bookmark_rows.values():
        if bookmark["folder_id"] not in folder_rows:
            bookmark["folder_id"] = None
        bookmark["tag_names"].sort(key=lambda tag: (tag.casefold(), tag))

    return Response(
        {
            "version": 1,
            "folders": [folder_rows[pk] for pk in sorted(folder_rows)],
            "bookmarks": [bookmark_rows[pk] for pk in sorted(bookmark_rows)],
        },
        headers={"Cache-Control": "private, no-store"},
    )
