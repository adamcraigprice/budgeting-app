// The Link page's component. Opening Plaid Link takes two posts to the same page: step=token
// for a link token made with the user's own keys, then, after Link succeeds, step=exchange
// with Link's one-time public token. The server answers JSON and keeps the access token.
// The reconnect page uses it too (Link update mode); its root's data-finishing attribute says
// what the last step is doing.
document.addEventListener("alpine:init", () => {
  window.Alpine.data("plaidLink", () => ({
    busy: false,
    status: "",
    error: "",
    finishing: "Linking and loading your accounts…",

    init() {
      this.$refs.open.hidden = false;
      if (this.$el.dataset.finishing) this.finishing = this.$el.dataset.finishing;
    },

    async open() {
      if (!window.Plaid) {
        this.error = "Plaid Link didn't load. Check your connection and reload the page.";
        return;
      }
      this.busy = true;
      this.error = "";
      this.status = "Opening Plaid Link…";
      const answer = await this.post({ step: "token" });
      if (!answer) return;
      const handler = window.Plaid.create({
        token: answer.link_token,
        onSuccess: (publicToken) => this.exchange(publicToken),
        onExit: (error) => {
          this.busy = false;
          this.status = "";
          if (error) this.error = "Plaid Link closed before it finished. Try again.";
        },
      });
      handler.open();
    },

    async exchange(publicToken) {
      this.busy = true;
      this.status = this.finishing;
      const answer = await this.post({ step: "exchange", public_token: publicToken });
      if (answer) window.location.assign(answer.redirect);
    },

    // Posts the page's form plus `fields`; returns the JSON answer, or null after showing
    // the error.
    async post(fields) {
      const body = new FormData(this.$refs.form);
      for (const [name, value] of Object.entries(fields)) body.append(name, value);
      try {
        const response = await fetch(window.location.href, {
          method: "POST",
          body,
          headers: { "X-CSRFToken": body.get("csrfmiddlewaretoken") },
          credentials: "same-origin",
        });
        const answer = await response.json();
        if (response.ok) return answer;
        this.fail((answer.errors || []).join(" ") || "Something went wrong. Try again.");
      } catch {
        this.fail("Couldn't reach the app. Check your connection and try again.");
      }
      return null;
    },

    fail(message) {
      this.busy = false;
      this.status = "";
      this.error = message;
    },
  }));
});
