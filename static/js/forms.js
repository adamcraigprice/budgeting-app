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

  const NO_ANSWER = "Copia didn't answer, so nothing was saved. What you typed is still here: try again in a moment.";
  const OLD_MS = 10 * 60 * 1000;
  const SIGN_IN = "/accounts/login/";
  let checked = Date.now(); // when this page last knew it was signed in

  // On a phone, a signal that lets nothing through: a tiny request goes before a form with typed
  // text. Only the first is this impatient, so a connection that's slow still saves.
  const TOUCH = window.matchMedia("(pointer: coarse)");
  const SMALLEST = document.currentScript.src;
  const REACHED_MS = 5000; // an answer this recent is enough
  let patience = 4000;
  let reached = 0; // when something last answered
  const timers = new WeakMap(); // each form's own GIVE_UP_MS

  // Asking before a form goes takes both of these. A browser without them (iOS 15, Chrome 102)
  // sends it the ordinary way, unasked.
  const CAN_ASK = Boolean(window.AbortSignal?.timeout && HTMLFormElement.prototype.requestSubmit);

  // Sends a form as its own button would (chat.js, palette.js). Before iOS 16 that takes a button.
  window.copiaSubmit = (form) => {
    if (form.requestSubmit) {
      form.requestSubmit();
      return;
    }
    const button = document.createElement("button");
    button.hidden = true;
    form.append(button);
    button.click();
    button.remove();
  };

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

  // The page may be older than the session (30 idle minutes) or than its last sign-in. Asked
  // before the form goes, so what was typed stays on the page either way: signed in, the form
  // goes with the token of a fresh page; signed out, it waits here. Nothing is stored.
  async function checkFirst(form, button) {
    busy(form, button);
    let page, html;
    try {
      page = await fetch(location.href, { signal: AbortSignal.timeout(GIVE_UP_MS) });
      html = await page.text();
    } catch {
      idle(form);
      say(form, NO_ANSWER);
      return;
    }
    if (page.redirected && new URL(page.url).pathname === SIGN_IN) {
      idle(form);
      const again = button?.textContent.trim() ? `press ${button.textContent.trim()} again` : "try again";
      const note = say(form, "You were away for a while, so you're signed out and nothing was saved. What you typed is still here: ");
      const link = document.createElement("a");
      link.href = SIGN_IN;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = "sign in in a new tab";
      note.append(link, `, then come back and ${again}.`);
      note.scrollIntoView({ block: "nearest" });
      return;
    }
    const now = new DOMParser().parseFromString(html, "text/html");
    const token = now.querySelector('[name="csrfmiddlewaretoken"]')?.value;
    if (token) {
      document.querySelectorAll('[name="csrfmiddlewaretoken"]').forEach((input) => (input.value = token));
    }
    checked = reached = Date.now();
    idle(form);
    form.requestSubmit(button);
  }

  // `data-keep-picks`: a form whose picks and ticks took as long as typing would.
  function hasTypedText(form) {
    if ("keepPicks" in form.dataset) return true;
    return [...form.elements].some(
      (field) =>
        field.matches("textarea, input:not([type=hidden], [type=checkbox], [type=radio], [type=file])") &&
        field.value.trim(),
    );
  }

  // Any answer will do. With none, the form was never sent: it stays, with everything in it.
  async function reachFirst(form, button) {
    busy(form, button);
    try {
      await fetch(SMALLEST, { method: "HEAD", cache: "no-store", signal: AbortSignal.timeout(patience) });
    } catch {
      patience = 15000;
      idle(form);
      say(form, NO_ANSWER);
      return;
    }
    reached = Date.now();
    idle(form);
    form.requestSubmit(button);
  }

  function quiet(form) {
    form.querySelectorAll(".form-note").forEach((note) => note.remove());
  }

  function busy(form, button) {
    form.dataset.sending = "";
    // Not `disabled`: the button would lose focus, and its own name and value.
    if (button) button.setAttribute("aria-busy", "true");
    const wait = "download" in form.dataset ? DOWNLOAD_MS : GIVE_UP_MS;
    timers.set(form, setTimeout(() => idle(form), wait));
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
    clearTimeout(timers.get(form)); // or the check's timer would end the sending that follows it
    delete form.dataset.sending;
    // `elements`, since a button can belong to a form it isn't inside.
    [...form.elements].forEach((field) => field.removeAttribute("aria-busy"));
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
    if (CAN_ASK && Date.now() - checked > OLD_MS && !document.querySelector(".app.signed-out")) {
      event.preventDefault();
      checkFirst(form, event.submitter);
      return;
    }
    if (TOUCH.matches && CAN_ASK && Date.now() - reached > REACHED_MS && hasTypedText(form)) {
      event.preventDefault();
      reachFirst(form, event.submitter);
      return;
    }
    busy(form, event.submitter);
  });

  // "Go back" on the page that says a form was refused (templates/403_csrf.html).
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-go-back]")) history.back();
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
      if (sentBy === "submit") window.copiaSubmit(form);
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
