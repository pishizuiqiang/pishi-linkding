from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from bookmarks.folders import FolderTree
from bookmarks.forms import FolderForm
from bookmarks.models import Folder


@login_required
def index(request: HttpRequest):
    tree = FolderTree(request.user)
    return render(request, "folders/index.html", {"nodes": tree.roots})


def _handle_form(request: HttpRequest, folder: Folder | None = None):
    form = FolderForm(
        request.user,
        request.POST if request.method == "POST" else None,
        instance=folder,
    )
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                saved_folder = form.save(commit=False)
                if folder is not None:
                    saved_folder.save(update_fields=["name"])
                else:
                    if saved_folder.parent_id is not None:
                        Folder.objects.select_for_update().get(
                            pk=saved_folder.parent_id, owner=request.user
                        )
                    saved_folder.save()
        except Folder.DoesNotExist:
            form.add_error("parent", "This folder is no longer available.")
        except IntegrityError:
            form.add_error("name", "A folder with this name already exists here.")
        else:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"id": saved_folder.pk})
            return redirect("linkding:folders.index")

    if request.method == "POST" and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        errors = [str(error) for errors in form.errors.values() for error in errors]
        return JsonResponse({"errors": errors}, status=422)

    return render(
        request,
        "folders/form.html",
        {"form": form, "folder": folder},
        status=422 if request.method == "POST" else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def new(request: HttpRequest):
    return _handle_form(request)


@login_required
@require_http_methods(["GET", "POST"])
def edit(request: HttpRequest, folder_id: int):
    folder = get_object_or_404(Folder, pk=folder_id, owner=request.user)
    return _handle_form(request, folder)


@login_required
@require_POST
def delete(request: HttpRequest, folder_id: int):
    try:
        with transaction.atomic():
            folder = get_object_or_404(
                Folder.objects.select_for_update(), pk=folder_id, owner=request.user
            )
            folder.delete()
    except IntegrityError:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"errors": ["Only empty folders can be deleted."]}, status=422)
        messages.error(request, "Only empty folders can be deleted.")
        return redirect("linkding:folders.edit", folder_id=folder_id)

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"id": folder_id})
    return redirect("linkding:folders.index")
