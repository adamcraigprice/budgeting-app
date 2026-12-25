// A file dragged over any page can be dropped there: it opens the import form in a dialog
// (templates/core/partials/drop.html), with the file already in it. The form and its script
// (imports.js) load the first time. On the import page itself the page's own form takes it.
(() => {
  const dialog = document.getElementById("drop-dialog");
  const veil = document.getElementById("drop-veil");
  if (!dialog || !veil) return;
  if (!dialog.showModal) {
    dialog.remove(); // before iOS 15.4: see palette.js
    return;
  }
  const body = dialog.querySelector("[data-drop-body]");

  const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
  const show = (on) => {
    veil.hidden = !on;
  };

  let script = null;
  function loadScript() {
    if (document.querySelector('script[src*="/imports"]')) return Promise.resolve();
    script ??= new Promise((resolve, reject) => {
      const tag = document.createElement("script");
      tag.src = dialog.dataset.script;
      tag.onload = resolve;
      tag.onerror = reject;
      document.head.append(tag);
    });
    return script;
  }

  async function open(files) {
    // The form picks these up as it starts (imports.js, init).
    window.copiaDropped = files;
    dialog.showModal();
    try {
      await loadScript();
      await window.htmx.ajax("GET", dialog.dataset.url, { target: body, swap: "innerHTML" });
    } catch {
      window.location.assign(dialog.dataset.page);
    }
  }

  window.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    // Without this the browser would leave the page to open the file.
    event.preventDefault();
    show(true);
  });
  window.addEventListener("dragleave", (event) => {
    if (event.relatedTarget === null) show(false);
  });
  window.addEventListener("drop", () => show(false), true);
  window.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    const files = [...event.dataTransfer.files];
    if (files.length === 0) return;
    if (document.querySelector("form.intake")) {
      window.dispatchEvent(new CustomEvent("copia-files", { detail: files }));
    } else {
      open(files);
    }
  });

  dialog.querySelector("[data-drop-close]").addEventListener("click", () => dialog.close());
  // Closed is forgotten: the next drop starts with a fresh form.
  dialog.addEventListener("close", () => body.replaceChildren());
})();
