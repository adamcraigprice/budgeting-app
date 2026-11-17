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
