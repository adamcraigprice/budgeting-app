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
  if (!(form instanceof HTMLFormElement) || !form.action.endsWith("/accounts/login/")) return;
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
