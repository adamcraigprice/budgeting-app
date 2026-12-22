// Connect your AI: the Cloudflare account ID field and each provider's setup guide show only
// for the provider picked in the dropdown. Without this script every field and guide shows,
// and the account ID's hint says it's for Cloudflare only.
document.addEventListener("alpine:init", () => {
  window.Alpine.data("aiConnect", () => ({
    provider: "",

    init() {
      this.pick();
    },

    pick() {
      const select = this.$root.querySelector("select[name='provider']");
      this.provider = select ? select.value : "";
    },

    get showAccountId() { return this.provider === "cloudflare"; },
    get showGroq() { return this.provider === "groq"; },
    get showCloudflare() { return this.provider === "cloudflare"; },
    get showAnthropic() { return this.provider === "anthropic"; },
    get showOpencodeGo() { return this.provider === "opencode_go"; },
  }));
});
