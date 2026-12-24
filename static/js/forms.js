// Every form in the app: one press sends it once and shows it's on its way, and with no
// connection it stays on the page, with everything typed in it. Loaded last, so a form another
// script answers itself (htmx, the chat, the import) has already been stopped when it gets here.
// The server has its own answer to a form sent twice (core/middleware.py, SentTwiceMiddleware).
// Below that, the forms htmx sends (a row's category picker, Dismiss on an insight): a change
// that didn't get through goes back to what's saved and says so. The chat says its own.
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

  // A note with a button after it.
  function offer(form, text, label, act) {
    const note = say(form, `${text} `);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "link";
    button.textContent = label;
    button.addEventListener("click", () => {
      quiet(form);
      act();
    });
    note.append(button);
    note.scrollIntoView({ block: "nearest" });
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

  // A form that came back with a mistake opens at the first one, and a screen reader reads it
  // there: the field (its message describes it), or the message about the whole form.
  document.addEventListener("DOMContentLoaded", () => {
    const wrong =
      document.querySelector('main [aria-invalid="true"]:not([type="hidden"])') ||
      document.querySelector("main form .errorlist");
    if (!wrong) return;
    for (let box = wrong.closest("details"); box; box = box.parentElement.closest("details")) {
      box.open = true;
    }
    if (wrong.matches(".errorlist")) wrong.tabIndex = -1;
    wrong.scrollIntoView({ block: "center" });
    wrong.focus({ preventScroll: true });
  });

  // ---------- Forms htmx sends ----------

  const NO_ANSWER_MS = 20000;

  function sentByHtmx(event) {
    const form = event.detail.elt;
    if (!(form instanceof HTMLFormElement)) return null; // a part of the page loading itself
    return form.closest("#chat-panel, #assistant-dock") ? null : form;
  }

  document.addEventListener("htmx:configRequest", (event) => {
    const form = sentByHtmx(event);
    if (!form) return;
    quiet(form);
    event.detail.timeout = NO_ANSWER_MS;
  });

  function notChanged(event) {
    const form = sentByHtmx(event);
    if (!form) return;
    const picked = [...new FormData(form)];
    form.reset(); // the page's own values are what's saved
    const status = event.type === "htmx:responseError" ? event.detail.xhr.status : 0;
    if ([403, 404, 410].includes(status)) {
      offer(form, "This page is out of date, so nothing was changed.", "Reload it", () => location.reload());
      return;
    }
    const why = status
      ? "Something went wrong, so nothing was changed."
      : navigator.onLine
        ? "Copia didn't answer, so this may not be saved."
        : "You're offline, so nothing was changed.";
    offer(form, why, "Try again", () => {
      picked.forEach(([name, value]) => {
        form.elements[name].value = value;
      });
      const sentBy = event.detail.requestConfig.triggeringEvent?.type || "submit";
      if (sentBy === "submit") form.requestSubmit();
      else window.htmx.trigger(form, sentBy);
    });
  }

  ["htmx:sendError", "htmx:responseError", "htmx:timeout"].forEach((name) =>
    document.addEventListener(name, notChanged),
  );

  // A picker that saves as soon as it changes (hx-trigger="change"). On Windows and Linux each
  // arrow or letter key on a closed picker is a change, so those wait for Enter, or for the
  // picker to be left; Escape puts it back. A choice from the open list is saved at once.
  const KEYS_HINT = "Enter saves, Esc puts it back";
  let key = "";

  function waiting(target) {
    const form = target instanceof HTMLSelectElement ? target.form : null;
    return form && "waiting" in form.dataset ? form : null;
  }

  function settle(form, save) {
    delete form.dataset.waiting;
    form.querySelectorAll(".keys-hint").forEach((hint) => hint.remove());
    if (save) window.htmx.trigger(form, "change");
    else form.reset();
  }

  function changed(select) {
    return !select.selectedOptions[0]?.defaultSelected;
  }

  document.addEventListener("pointerdown", () => (key = ""), true);

  document.addEventListener(
    "keydown",
    (event) => {
      key = event.altKey ? "" : event.key; // Alt and an arrow open the list
      const form = waiting(event.target);
      if (!form || (key !== "Enter" && key !== "Escape")) return;
      event.preventDefault();
      settle(form, key === "Enter" && changed(event.target));
    },
    true,
  );

  document.addEventListener(
    "change",
    (event) => {
      const form = event.target instanceof HTMLSelectElement ? event.target.form : null;
      if (!form || form.getAttribute("hx-trigger") !== "change") return;
      const stepped = /^(Arrow|Page|Home$|End$)/.test(key) || (key.length === 1 && key !== " ");
      if (!stepped) return;
      event.stopPropagation(); // before htmx, which listens on the form
      quiet(form);
      if ("waiting" in form.dataset) return;
      form.dataset.waiting = "";
      const hint = document.createElement("small");
      hint.className = "keys-hint";
      hint.setAttribute("role", "status");
      form.append(hint);
      hint.textContent = KEYS_HINT;
    },
    true,
  );

  document.addEventListener("focusout", (event) => {
    const form = waiting(event.target);
    if (form) settle(form, changed(event.target));
  });
})();
