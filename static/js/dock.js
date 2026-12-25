// The assistant panel base.html draws on every page with AI on: the chat, docked beside the
// page on wide screens, over it on narrower ones, a full-screen sheet on phones (app.css).
// This component only opens and closes it; the chat inside is loaded and run by htmx
// (`/ai/panel/`), and its wait notice by chat.js.
// - The Ask button toggles it. On phones the bottom bar's Assistant item opens it instead.
// - Opening moves focus into the panel; closing (the Close button, or Escape from inside it)
//   puts focus back on what opened it. Beside the page it is a plain region, so Tab moves
//   between the page and the panel; as a sheet it covers the page, so it is a modal dialog
//   and the page behind is inert.
// - On a phone Back closes the sheet and leaves the page as it was (back.js).
// - Whether it is open is remembered in localStorage, so it is still open after a
//   navigation (not as a sheet, which would hide the page just opened). Storage that is
//   blocked or full changes nothing else.
// - A starter question fills the question box; it is sent only when the user presses Ask. A
//   one-tap question (chat.js, [data-ask]) opens the panel and is asked as soon as it can be.
// Without this script the Ask button is a plain link to the Assistant page.
document.addEventListener("alpine:init", () => {
  const KEY = "assistant-open";
  const SHEET = "(max-width: 899px)";

  function recall() {
    try {
      return window.localStorage.getItem(KEY) === "1";
    } catch {
      return false;
    }
  }

  function remember(open) {
    try {
      if (open) window.localStorage.setItem(KEY, "1");
      else window.localStorage.removeItem(KEY);
    } catch {
      // The panel just won't reopen by itself.
    }
  }

  window.Alpine.data("dock", () => ({
    open: false,
    sheet: false,
    opener: null,
    refocus: false,
    question: "",

    init() {
      this.panel = this.$root.querySelector("#assistant-dock");
      this.ask = this.$root.querySelector("[data-dock-ask]");
      this.shut = () => this.close();
      // With this script the link is a toggle button (Space presses it too).
      this.ask.setAttribute("role", "button");
      this.ask.addEventListener("keydown", (event) => {
        if (event.key === " ") {
          event.preventDefault();
          this.toggle();
        }
      });

      this.media = window.matchMedia(SHEET);
      this.sheet = this.media.matches;
      this.media.addEventListener("change", () => {
        this.sheet = this.media.matches;
        this.cover();
      });
      const view = window.visualViewport;
      if (view) ["resize", "scroll"].forEach((name) => view.addEventListener(name, () => this.fit()));
      if (!this.sheet && recall()) this.open = true;

      // Requests from inside the panel: keep focus in it when its content is replaced, and say
      // so when the chat can't be loaded. (chat.js shows the newest message.)
      document.body.addEventListener("htmx:beforeRequest", (event) => {
        if (this.inPanel(event.target)) this.refocus = this.inPanel(document.activeElement);
      });
      document.body.addEventListener("htmx:afterSettle", (event) => {
        if (this.inPanel(event.target)) this.settled();
      });
      window.addEventListener("copia:ask", (event) => {
        this.question = event.detail.question;
        this.show(event.detail.opener);
        this.send();
      });
      const failed = (event) => {
        if (this.inPanel(event.target)) this.failed();
      };
      document.body.addEventListener("htmx:responseError", failed);
      document.body.addEventListener("htmx:sendError", failed);
    },

    get closed() {
      return !this.open;
    },

    get appClass() {
      return this.open ? "dock-open" : "";
    },

    get role() {
      return this.open && this.sheet ? "dialog" : null;
    },

    get modal() {
      return this.open && this.sheet ? "true" : null;
    },

    inPanel(node) {
      return Boolean(node && this.panel.contains(node));
    },

    toggle() {
      if (this.open) this.close();
      else this.show(this.ask);
    },

    // The bottom bar's Assistant item: on phones it opens the sheet; on wider screens it
    // stays a link to the Assistant page.
    openFromNav(event) {
      if (!this.sheet) return;
      event.preventDefault();
      this.show(event.currentTarget);
    },

    show(opener) {
      this.opener = opener;
      this.open = true;
      remember(true);
      this.panel.hidden = false;
      this.cover();
      this.focusInside();
    },

    close() {
      if (!this.open) return;
      this.open = false;
      remember(false);
      this.cover();
      const back = this.opener && this.opener.isConnected ? this.opener : this.ask;
      this.opener = null;
      back.focus();
    },

    onEscape() {
      // An open dialog (the search palette) takes this one.
      if (document.querySelector("dialog[open]")) return;
      if (this.open && (this.sheet || this.inPanel(document.activeElement))) this.close();
    },

    // As a sheet the panel covers the page: nothing behind it can be reached.
    cover() {
      const behind = this.open && this.sheet;
      for (const element of this.$root.children) {
        if (element !== this.panel) element.inert = behind;
      }
      if (behind) window.copiaCover(this.shut);
      else window.copiaUncover(this.shut);
      this.fit();
    },

    // A phone's keyboard lies over the bottom of the screen: the sheet is as tall as what's
    // left, so the question box and its button stay above the keyboard. (Not while zoomed in,
    // when what's visible is only a part of the sheet.)
    fit() {
      const view = window.visualViewport;
      const fits = view && this.open && this.sheet && view.scale < 1.05;
      this.panel.style.top = fits ? `${view.offsetTop}px` : "";
      this.panel.style.height = fits ? `${view.height}px` : "";
    },

    // The question box when it's there (not on phones, where that would open the keyboard
    // over the chat), else the panel itself.
    focusInside() {
      const box = this.panel.querySelector("#chat-message");
      const target = box && !box.disabled && !this.sheet ? box : this.panel;
      target.focus({ preventScroll: true });
    },

    // Asks the one-tap question, now or once the chat has loaded (settled).
    send() {
      if (this.question && window.copiaAsk(this.question)) this.question = "";
    },

    settled() {
      this.send();
      if (this.open && this.refocus) this.focusInside();
      this.refocus = false;
    },

    failed() {
      this.question = ""; // not asked later, out of the blue
      const loading = this.panel.querySelector(".dock-loading");
      if (loading) {
        loading.textContent = "The assistant couldn't be loaded. Reload the page to try again.";
      }
    },

    useStarter(event) {
      const starter = event.target.closest("[data-starter]");
      const box = this.panel.querySelector("#chat-message");
      if (!starter || !box) return;
      box.value = starter.dataset.starter;
      box.dispatchEvent(new Event("input", { bubbles: true }));
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    },
  }));
});
