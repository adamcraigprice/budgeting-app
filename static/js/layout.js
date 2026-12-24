// The layout's one component: a <details> menu (the account menu, a tab row's "More") that
// closes on a click outside it or on Escape. Without JS it's a plain <details>: it opens and
// closes on its summary, so every page is still reachable.
document.addEventListener("alpine:init", () => {
  window.Alpine.data("menu", () => ({
    close() {
      this.$root.open = false;
    },

    closeAndFocus() {
      if (!this.$root.open) return;
      this.$root.open = false;
      this.$root.querySelector("summary").focus();
    },
  }));
});

// The sign-in form: one press sends it; the button stays disabled for a few seconds so a
// double click doesn't send it twice (the server refuses a repeat anyway, apps/users/login.py).
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  // Not form.action: a field or button named "action" would be found instead.
  if (!(form.getAttribute("action") || "").endsWith("/accounts/login/")) return;
  const buttons = form.querySelectorAll("button[type=submit], input[type=submit]");
  buttons.forEach((button) => {
    // After this submit has been sent, or the click wouldn't count as the submitter.
    setTimeout(() => {
      button.disabled = true;
    }, 0);
    setTimeout(() => {
      button.disabled = false;
    }, 3000);
  });
});

// A tab row wider than the screen scrolls; the current tab starts in view.
document.addEventListener("DOMContentLoaded", () => {
  const tab = document.querySelector(".section-tabs > ul [aria-current]");
  if (!tab) return;
  const row = tab.closest("ul");
  row.scrollLeft = tab.offsetLeft - row.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2;
});

// On a phone a table with more columns than fit becomes a list (app.css, ".stacks"): each row
// a block, each value under its own column's heading, read here from the table itself. Tables
// of months, all numbers, keep their columns and scroll sideways instead. Without this script
// every table scrolls. The roles keep it a table to screen readers once CSS changes its display.
(() => {
  const FROM = 4;
  const MONTHS_FROM = 7;

  function label(table) {
    const heads = [...table.querySelectorAll("thead th")];
    if (heads.length < FROM || table.matches(".ledger, .heatmap, .holdings-entry")) return;
    const actions = heads[heads.length - 1].textContent.trim() === "Actions";
    if (heads.length >= MONTHS_FROM && !actions) return;
    table.classList.add("stacks");
    table.setAttribute("role", "table");
    table.querySelectorAll("thead, tbody, tfoot").forEach((part) => part.setAttribute("role", "rowgroup"));
    table.querySelectorAll("tr").forEach((row) => row.setAttribute("role", "row"));
    heads.forEach((head) => head.setAttribute("role", "columnheader"));
    table.querySelectorAll("tbody tr, tfoot tr").forEach((row) => {
      let column = 0;
      for (const cell of row.cells) {
        cell.setAttribute("role", cell.tagName === "TH" ? "rowheader" : "cell");
        if (column > 0 && heads[column]) cell.dataset.label = heads[column].textContent.trim();
        column += cell.colSpan;
      }
    });
  }

  const all = () => document.querySelectorAll(".table-scroll > table").forEach(label);
  document.addEventListener("DOMContentLoaded", all);
  document.addEventListener("htmx:afterSettle", all);
})();
