// The chat's rate-limit notice (templates/ai/partials/chat_panel.html). It says why the AI is
// waiting and counts down the estimated wait, in two cases:
// - a turn kept between requests (the server renders data-seconds and data-reason; htmx
//   resumes it at the reset by itself), and
// - a wait inside an open chat request: while any htmx request from the chat panel is open,
//   it asks data-url every 2 seconds whether that request is waiting, and shows it when so.
// The countdown is visual (aria-hidden); a polite live region says the reason and the time
// left when the wait starts, every 15 seconds and when it's over. Without this script the
// server's text still shows, and the hidden htmx trigger or the "Try now" button resumes.
//
// It also takes questions from the page itself: a [data-ask] button or a [data-ask-form] box
// (apps/ai/templatetags/ask.py) asks in the chat on the page, or in the assistant panel, which
// dock.js opens first. A saved chat with several questions opens at the latest one.
(() => {
  document.addEventListener("DOMContentLoaded", () => {
    grow();
    const asked = document.querySelectorAll(".chat-card .chat-message.user");
    if (asked.length > 1 && !location.hash) asked[asked.length - 1].scrollIntoView();
  });

  // What was asked, without the bubble shown while it's sent.
  function questions(panel) {
    return [...panel.querySelectorAll(".chat-message.user:not([data-sending])")];
  }

  // An answer reads from its start: a new question goes to the top (in the panel, where the
  // messages scroll by themselves, always; on the chat page when the answer doesn't fit). Any
  // other change, like a proposal's Reject, leaves the messages where they were.
  let left = null;

  document.addEventListener("htmx:beforeSwap", () => {
    const panel = document.getElementById("chat-panel");
    const scroller = panel && panel.querySelector(".chat-scroll");
    left = scroller && { asked: questions(panel).length, top: scroller.scrollTop };
  });

  document.addEventListener("htmx:afterSettle", (event) => {
    const panel = document.getElementById("chat-panel");
    if (!panel || !(panel === event.target || event.target.contains(panel))) return;
    grow();
    const asked = questions(panel);
    const latest = asked[asked.length - 1];
    if (!latest) return;
    const docked = latest.closest(".dock .chat-scroll");
    if (left && left.asked === asked.length) {
      if (docked) docked.scrollTop = left.top;
      return;
    }
    const { top } = latest.getBoundingClientRect();
    if (docked) {
      docked.scrollTop += top - docked.getBoundingClientRect().top;
      return;
    }
    const form = panel.querySelector("#chat-form");
    const room = form ? form.getBoundingClientRect().top : window.innerHeight;
    const end = panel.querySelector(".chat-log").getBoundingClientRect().bottom;
    if (top < 0 || end > room) latest.scrollIntoView();
  });

  // The question box grows with what's typed (app.css, field-sizing). For browsers that can't:
  function grow() {
    const box = document.getElementById("chat-message");
    if (!box || CSS.supports("field-sizing", "content")) return;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
  }

  document.addEventListener("input", (event) => {
    if (event.target.id === "chat-message") grow();
  });

  // Puts the question in the chat's box and sends it. False while there's no box to use (the
  // panel is still loading, or another question is being answered).
  window.copiaAsk = (question) => {
    const form = document.getElementById("chat-form");
    const box = form && form.querySelector("#chat-message");
    if (!box || box.disabled) return false;
    box.value = question;
    window.copiaSubmit(form);
    return true;
  };

  // Asks in the panel when the page has one, else in the chat on the page. False when there's
  // no chat to ask in (the setup chat only sets things up).
  function ask(question, opener) {
    if (document.querySelector("[data-setup-chat]")) return false;
    if (!document.getElementById("assistant-dock")) return window.copiaAsk(question);
    window.dispatchEvent(new CustomEvent("copia:ask", { detail: { question, opener } }));
    return true;
  }
  window.copiaAskFrom = ask;

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-ask]");
    if (!button || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    if (!ask(button.dataset.ask, button) && button.href) window.location.assign(button.href);
  });

  // The question box on a page (the `ask_box` template tag).
  document.addEventListener("submit", (event) => {
    const form = event.target.closest("[data-ask-form]");
    if (!form) return;
    const box = form.elements.message;
    const question = box.value.trim();
    event.preventDefault();
    if (question && ask(question, box)) box.value = "";
  });

  // Enter sends, Shift+Enter starts a new line. On a touch screen Enter stays a new line: the
  // keyboard has no Shift+Enter there.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    if (event.target.id !== "chat-message" || !window.matchMedia("(pointer: fine)").matches) return;
    event.preventDefault();
    if (event.target.value.trim()) window.copiaSubmit(event.target.form);
  });

  const NEXT = ".follow-ups, .ask-ai"; // what to do after the last answer

  // What was asked shows in the chat at once, with a sign the AI is on it: an answer can take a
  // while. The answer replaces the whole panel; a request that fails puts the question back
  // and says why.
  function bubble(role, who) {
    const item = document.createElement("li");
    item.className = `chat-message ${role}`;
    item.dataset.sending = "";
    const name = document.createElement("p");
    name.className = "chat-who";
    name.textContent = who;
    const body = document.createElement("div");
    body.className = "chat-body";
    item.append(name, body);
    return { item, body };
  }

  // Says what went wrong where the server's own messages go (chat_panel.html).
  function problem(panel, text) {
    const message = document.createElement("li");
    message.className = "message error";
    message.textContent = text;
    const list = document.createElement("ul");
    list.className = "messages";
    list.setAttribute("role", "alert");
    list.append(message);
    const wait = panel.querySelector(".chat-wait");
    if (wait) wait.before(list);
    else panel.append(list);
    list.scrollIntoView({ block: "center" }); // clear of the question box over a phone's page
  }

  document.addEventListener("htmx:beforeRequest", (event) => {
    // (The chat's own form and the example buttons; not a proposal's Confirm, which has no message.)
    const panel = document.getElementById("chat-panel");
    const form = event.detail.elt;
    if (!panel || !panel.contains(form) || !(form instanceof HTMLFormElement)) return;
    const box = form.elements.message;
    if (!box) return;
    // What went wrong last time isn't about this question.
    panel.querySelectorAll('.messages[role="alert"]').forEach((each) => each.remove());
    let log = panel.querySelector(".chat-log");
    if (!log) {
      log = document.createElement("ol");
      log.className = "chat-log";
      log.dataset.sending = ""; // goes again with the question when the request fails
      const examples = panel.querySelector(".chat-examples");
      if (examples) {
        examples.hidden = true;
        examples.before(log);
      } else {
        panel.prepend(log);
      }
    }
    panel.querySelectorAll(NEXT).forEach((each) => (each.hidden = true));
    const asked = bubble("user", "You");
    asked.body.textContent = box.value;
    const thinking = bubble("assistant thinking", "AI");
    thinking.item.setAttribute("aria-hidden", "true"); // the form's status line says it
    thinking.body.append(...[1, 2, 3].map(() => document.createElement("span")));
    log.append(asked.item, thinking.item);
    thinking.item.scrollIntoView({ block: "nearest" });
    const main = panel.querySelector("#chat-message");
    if (main) main.dataset.asked = box.value;
    if (box === main) {
      box.value = "";
      grow();
    }
  });

  document.addEventListener("htmx:afterRequest", (event) => {
    if (event.detail.successful) return;
    const panel = document.getElementById("chat-panel");
    if (!panel || !panel.contains(event.detail.elt)) return;
    panel.querySelectorAll("[data-sending]").forEach((item) => item.remove());
    const examples = panel.querySelector(".chat-examples");
    if (examples) examples.hidden = false;
    panel.querySelectorAll(NEXT).forEach((each) => (each.hidden = false));
    const why = event.detail.xhr?.status ? "Something went wrong." : "No connection.";
    const box = panel.querySelector("#chat-message");
    if (!box?.dataset.asked) return problem(panel, `${why} Try again in a moment.`);
    if (!box.value) box.value = box.dataset.asked;
    delete box.dataset.asked;
    grow();
    problem(panel, `${why} Your question is still here: try again in a moment.`);
  });
})();

document.addEventListener("alpine:init", () => {
  const POLL_MS = 2000;
  const TICK_MS = 1000;
  const ANNOUNCE_EVERY = 15;

  // Says the same as chat.wait_words in Python.
  function waitWords(seconds) {
    if (seconds <= 0) return "Any moment now.";
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    const parts = [];
    if (minutes) parts.push(`${minutes} minute${minutes === 1 ? "" : "s"}`);
    if (rest) parts.push(`${rest} second${rest === 1 ? "" : "s"}`);
    return `About ${parts.join(" ")}.`;
  }

  window.Alpine.data("chatWait", () => ({
    idle: true,
    reason: "",
    words: "",
    announcement: "",
    until: 0,
    doneWords: "Any moment now.",
    lastAnnounced: null,
    ticker: null,
    poller: null,

    init() {
      const data = this.$root.dataset;
      this.url = data.url;
      if (data.seconds !== undefined) {
        const seconds = Number(data.seconds);
        const ends = Date.now() + seconds * 1000;
        this.idle = false;
        this.reason = data.reason || "";
        this.words = waitWords(seconds);
        // Let the live region exist before it changes, so screen readers announce it.
        setTimeout(() => this.show((ends - Date.now()) / 1000, this.reason, "", true), 300);
      }
      this.onStart = (event) => {
        if (this.fromPanel(event)) this.watch();
      };
      this.onEnd = (event) => {
        if (this.fromPanel(event)) this.unwatch();
      };
      document.body.addEventListener("htmx:beforeRequest", this.onStart);
      document.body.addEventListener("htmx:afterRequest", this.onEnd);
    },

    destroy() {
      document.body.removeEventListener("htmx:beforeRequest", this.onStart);
      document.body.removeEventListener("htmx:afterRequest", this.onEnd);
      this.unwatch();
      clearInterval(this.ticker);
    },

    fromPanel(event) {
      const panel = document.getElementById("chat-panel");
      return Boolean(panel && event.detail && panel.contains(event.detail.elt));
    },

    watch() {
      this.unwatch();
      this.poller = setInterval(() => this.check(), POLL_MS);
    },

    unwatch() {
      clearInterval(this.poller);
      this.poller = null;
    },

    async check() {
      try {
        const response = await fetch(this.url, {
          headers: { Accept: "application/json" },
          cache: "no-store",
          credentials: "same-origin",
        });
        if (!response.ok) return;
        const data = await response.json();
        if (data.waiting && this.poller) this.show(data.seconds, data.reason, "Sending now…");
      } catch {
        // A missed check just leaves the notice as it was.
      }
    },

    show(seconds, reason, doneWords, force = false) {
      const until = Date.now() + seconds * 1000;
      // Polls repeat the same wait: only a new reason or a different end restarts it.
      const fresh = reason !== this.reason || Math.abs(until - this.until) > 3000;
      if (!force && !fresh && !this.idle) return;
      this.until = until;
      this.reason = reason;
      this.doneWords = doneWords || "Any moment now.";
      this.idle = false;
      this.lastAnnounced = null;
      if (!this.ticker) this.ticker = setInterval(() => this.tick(), TICK_MS);
      this.tick();
    },

    tick() {
      const left = Math.max(0, Math.ceil((this.until - Date.now()) / 1000));
      this.words = left > 0 ? waitWords(left) : this.doneWords;
      const due =
        this.lastAnnounced === null ||
        (left > 0 && left % ANNOUNCE_EVERY === 0 && left !== this.lastAnnounced) ||
        (left === 0 && this.lastAnnounced !== 0);
      if (due) {
        this.lastAnnounced = left;
        this.announcement = `${this.reason} ${this.words}`.trim();
      }
      if (left === 0) {
        clearInterval(this.ticker);
        this.ticker = null;
      }
    },
  }));
});
