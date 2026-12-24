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
// dock.js opens first.
(() => {
  // Puts the question in the chat's box and sends it. False while there's no box to use (the
  // panel is still loading, or another question is being answered).
  window.copiaAsk = (question) => {
    const form = document.getElementById("chat-form");
    const box = form && form.querySelector("#chat-message");
    if (!box || box.disabled) return false;
    box.value = question;
    form.requestSubmit();
    return true;
  };

  // Asks in the panel when the page has one, else in the chat on the page.
  function ask(question, opener) {
    if (!document.getElementById("assistant-dock")) return window.copiaAsk(question);
    window.dispatchEvent(new CustomEvent("copia:ask", { detail: { question, opener } }));
    return true;
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-ask]");
    if (!button || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    if (!ask(button.dataset.ask, button)) window.location.assign(button.href);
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
