// The layout's one component: the sidebar's Menu button on narrow screens. Without JS the
// button stays hidden and the navigation shows expanded, so every page is still reachable.
document.addEventListener("alpine:init", () => {
  window.Alpine.data("navMenu", () => ({
    open: false,
    enhanced: false,

    init() {
      this.$refs.toggle.hidden = false;
      this.enhanced = true;
    },

    get classes() {
      return { "has-menu": this.enhanced, "is-open": this.open };
    },

    get expanded() {
      return this.open ? "true" : "false";
    },

    toggle() {
      this.open = !this.open;
    },

    close() {
      if (!this.open) return;
      this.open = false;
      this.$refs.toggle.focus();
    },
  }));
});
