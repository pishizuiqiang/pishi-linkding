const storageKey = "linkding-folder-manager-collapsed";

function getCollapsed() {
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
    return new Set(Array.isArray(value) ? value.map(String) : []);
  } catch {
    return new Set();
  }
}

function saveCollapsed(collapsed) {
  try {
    sessionStorage.setItem(storageKey, JSON.stringify([...collapsed]));
  } catch {
    // The tree remains usable if browser storage is unavailable.
  }
}

function setupFolderManager() {
  const root = document.querySelector("[data-folder-manager]");
  if (!root || root.dataset.ready) return;
  root.dataset.ready = "true";
  const dialog = root.querySelector("dialog");
  const form = dialog.querySelector("form");
  const name = form.elements.name;
  const parent = form.elements.parent;
  const errors = dialog.querySelector(".folder-dialog-errors");
  const title = dialog.querySelector("h2");
  const description = dialog.querySelector("[data-folder-description]");
  const nameGroup = dialog.querySelector("[data-folder-name-group]");
  const submit = dialog.querySelector("[data-folder-submit]");
  let opener;
  let action;
  const collapsed = getCollapsed();

  root.querySelectorAll(".folder-toggle").forEach((toggle) => {
    const children = document.getElementById(
      toggle.getAttribute("aria-controls"),
    );
    const id = children.dataset.folderChildren;
    const setExpanded = (expanded) => {
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.textContent = expanded ? "▾" : "▸";
      children.hidden = !expanded;
    };
    setExpanded(!collapsed.has(id));
    toggle.addEventListener("click", () => {
      const expanded = toggle.getAttribute("aria-expanded") !== "true";
      setExpanded(expanded);
      if (expanded) collapsed.delete(id);
      else collapsed.add(id);
      saveCollapsed(collapsed);
    });
  });

  root.addEventListener("click", (event) => {
    const button = event.target.closest("[data-folder-action]");
    if (!button) return;
    opener = button;
    action = button.dataset.folderAction;
    form.action = button.dataset.url;
    name.value = action === "rename" ? button.dataset.name : "";
    parent.value = button.dataset.parent || "";
    nameGroup.hidden = action === "delete";
    name.required = action !== "delete";
    title.textContent =
      action === "delete"
        ? "Delete folder"
        : action === "rename"
          ? "Rename folder"
          : "New folder";
    description.textContent =
      action === "delete"
        ? `Delete “${button.dataset.name}”? Only empty folders can be deleted.`
        : action === "create" && button.dataset.parent
          ? `Parent folder: ${button.dataset.name}`
          : "";
    submit.textContent = action === "delete" ? "Delete" : "Save";
    errors.textContent = "";
    dialog.showModal();
    if (action !== "delete") name.focus();
  });
  dialog
    .querySelector("[data-folder-cancel]")
    .addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => opener?.focus());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    errors.textContent = "";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { "X-Requested-With": "XMLHttpRequest" },
        credentials: "same-origin",
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        errors.textContent = (
          data.errors || ["This folder is unavailable or the request failed."]
        ).join(" ");
        return;
      }
      if (action === "create" && parent.value) {
        collapsed.delete(parent.value);
        saveCollapsed(collapsed);
      }
      window.location.reload();
    } catch {
      errors.textContent =
        "Could not save. Check your connection and try again.";
    } finally {
      submit.disabled = false;
    }
  });
}

document.addEventListener("turbo:load", setupFolderManager);
