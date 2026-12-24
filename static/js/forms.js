// Every form in the app: one press sends it once and shows it's on its way, and with no
// connection it stays on the page, with everything typed in it. Loaded last, so a form another
// script answers itself (htmx, the chat, the import) has already been stopped when it gets here.
// The server has its own answer to a form sent twice (core/middleware.py, SentTwiceMiddleware).
(() => {
  const GIVE_UP_MS = 20000; // a press that led nowhere (the browser's Stop): it can go again
  const DOWNLOAD_MS = 3000; // a form that answers with a file, so the page stays

  const OFFLINE = "You're offline, so nothing was saved. What you typed is still here: try again once you're connected.";

  // Says something next to the form's buttons, where the press was.
  function say(form, text) {
    quiet(form);
    const note = document.createElement("p");
    note.className = "form-note";
    note.setAttribute("role", "alert");
    form.append(note);
    note.textContent = text; // after it's on the page, or a screen reader says nothing
    note.scrollIntoView({ block: "nearest" });
    return note;
  }

  function quiet(form) {
    form.querySelectorAll(".form-note").forEach((note) => note.remove());
  }

  function busy(form, button) {
    form.dataset.sending = "";
    // Not `disabled`: the button would lose focus, and its own name and value.
    if (button) button.setAttribute("aria-busy", "true");
    setTimeout(() => idle(form), "download" in form.dataset ? DOWNLOAD_MS : GIVE_UP_MS);
  }

  function idle(form) {
    delete form.dataset.sending;
    form.querySelectorAll("[aria-busy]").forEach((button) => button.removeAttribute("aria-busy"));
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (event.defaultPrevented || !(form instanceof HTMLFormElement)) return;
    // getAttribute: a field named "method" or "action" would answer for the property.
    if ((form.getAttribute("method") || "").toLowerCase() !== "post") return;
    if ("sending" in form.dataset) {
      event.preventDefault();
      return;
    }
    quiet(form);
    if (!navigator.onLine) {
      event.preventDefault();
      say(form, OFFLINE);
      return;
    }
    busy(form, event.submitter);
  });

  // Back to a page the browser kept: its forms can be sent again.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) document.querySelectorAll("form[data-sending]").forEach(idle);
  });
})();
