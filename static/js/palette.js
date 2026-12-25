// Search or ask, on every signed-in page (templates/core/partials/palette.html): Ctrl K or
// Cmd K, "/" outside a text box, or the sidebar's button. The rows are the server's own links
// (apps/core/navigation.py); this only filters and orders them, and adds what was typed as a
// search and, with AI on, as a question. Arrow keys move between the rows; Enter in the box
// takes the first one. It sends nothing anywhere while you type.
document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("palette");
  if (!dialog) return;
  if (!dialog.showModal) {
    dialog.remove(); // before iOS 15.4 a dialog is only text at the end of the page
    return;
  }
  const input = dialog.querySelector("#palette-input");
  const list = dialog.querySelector(".palette-list");
  const rows = [...list.children];
  const ask = rows.find((row) => row.dataset.typed === "ask");
  const find = rows.find((row) => row.dataset.typed === "find");
  const commands = rows.filter((row) => !row.dataset.typed);
  const openers = document.querySelectorAll("[data-palette-open]");

  if (/Mac|iPhone|iPad/.test(navigator.platform)) {
    openers.forEach((button) => {
      const key = button.querySelector("kbd");
      if (key) key.textContent = "⌘ K";
    });
  }

  const label = (row) => row.querySelector("a > span").textContent.toLowerCase();

  // How well a command fits: 0 not at all, more for a label starting with what was typed. On its
  // other names alone, a page (what you have) comes before a form that adds one: "rent" is Bills.
  function score(row, words, text) {
    const name = label(row);
    const all = `${name} ${row.dataset.words}`;
    if (!words.every((word) => all.includes(word))) return 0;
    if (name.startsWith(text)) return 3;
    if (words.every((word) => name.includes(word))) return 2;
    return "adds" in row.dataset ? 0.5 : 1;
  }

  function filter() {
    const typed = input.value.trim();
    const text = typed.toLowerCase();
    const words = text.split(/\s+/).filter(Boolean);
    const found = commands
      .map((row, index) => ({ row, index, score: typed ? score(row, words, text) : 1 }))
      .sort((a, b) => b.score - a.score || a.index - b.index);
    for (const { row, score: fits } of found) {
      row.hidden = !fits || (!typed && "later" in row.dataset);
    }
    for (const row of [ask, find]) {
      if (!row) continue;
      row.hidden = !typed;
      row.querySelector("[data-typed-text]").textContent = typed;
    }
    const link = find.querySelector("a");
    link.href = `${link.pathname}?q=${encodeURIComponent(typed)}`;
    // A question reads like one: several words. Otherwise what matched comes first.
    const question = words.length > 3 || typed.endsWith("?");
    const typedRows = [question ? ask : find, question ? find : ask].filter(Boolean);
    const matched = found.map((item) => item.row);
    list.append(...(question ? [...typedRows, ...matched] : [...matched, ...typedRows]));
    list.scrollTop = 0;
  }

  const targets = () =>
    [...list.children].filter((row) => !row.hidden).map((row) => row.firstElementChild);

  function open() {
    if (dialog.open) return;
    input.value = "";
    filter();
    dialog.showModal();
    input.focus();
    window.copiaCover(shut); // on a phone Back closes it (back.js)
  }

  const shut = () => dialog.close();
  dialog.addEventListener("close", () => window.copiaUncover(shut));

  function askTyped() {
    const question = input.value.trim();
    dialog.close();
    if (window.copiaAskFrom && window.copiaAskFrom(question, null)) return;
    // No chat here. Keep the box's step in the history (back.js), as something else covering the
    // page would: taking it away would stop this page change.
    window.copiaCover(() => {});
    const url = ask.querySelector("[data-palette-ask]").dataset.url;
    window.location.assign(`${url}?ask=${encodeURIComponent(question)}`);
  }

  openers.forEach((button) => {
    button.hidden = false;
    button.addEventListener("click", open);
  });

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (dialog.open) dialog.close();
      else open();
      return;
    }
    const typing = event.target.closest("input, textarea, select, [contenteditable], dialog");
    if (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      open();
    }
  });

  input.addEventListener("input", filter);

  dialog.addEventListener("keydown", (event) => {
    const visible = targets();
    const at = visible.indexOf(document.activeElement);
    if (event.key === "ArrowDown") {
      event.preventDefault();
      visible[Math.min(at + 1, visible.length - 1)]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (at > 0) visible[at - 1].focus();
      else input.focus();
    } else if (event.key === "Enter" && document.activeElement === input && !event.isComposing) {
      event.preventDefault();
      visible[0]?.click();
    }
  });

  dialog.addEventListener("click", (event) => {
    // The dialog itself is only hit outside its content: the backdrop.
    if (event.target === dialog || event.target.closest("[data-palette-close]")) dialog.close();
    else if (event.target.closest("[data-palette-ask]")) askTyped();
    else if (event.target.closest("[data-palette-sign-out]")) {
      // One press, as in the account menu; the link's own page asks first.
      event.preventDefault();
      window.copiaSubmit(document.querySelector(".account-menu form"));
    }
  });
});
