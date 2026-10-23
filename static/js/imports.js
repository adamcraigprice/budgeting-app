// The statement upload page: pick several files, give each its account, and send them one per
// request (Vercel caps a request body at 4.5 MB) into one review. A file in a layout we don't
// recognise comes back with a column-mapping form, shown under the table and sent with the file
// on the next upload. Without this script the form uploads a single file.
document.addEventListener("alpine:init", () => {
  const MAX_BYTES = 4 * 1024 * 1024;

  window.Alpine.data("importUpload", () => ({
    files: [],
    accounts: [],
    uploading: false,
    error: "",
    reviewUrl: "",

    init() {
      this.accounts = JSON.parse(document.getElementById("import-accounts").textContent);
      this.field("file").multiple = true;
      // Checked here instead, since the single account picker hides once files are picked.
      this.$root.noValidate = true;
    },

    field(name) {
      return this.$root.querySelector(`[name="${name}"]`);
    },

    get single() {
      return this.files.length === 0;
    },

    get several() {
      return this.files.length > 0;
    },

    pick() {
      const account = this.field("account").value;
      this.error = "";
      this.files = Array.from(this.field("file").files, (file, index) => ({
        key: `${index}-${file.name}`,
        panel: index,
        file,
        name: file.name,
        account,
        done: false,
        status: file.size > MAX_BYTES ? "Too big: statement files can be at most 4 MB." : "",
        mappingHtml: "",
      }));
    },

    async upload() {
      const waiting = this.files.filter((item) => !item.done);
      if (waiting.length === 0) {
        this.error = "Pick at least one statement file.";
        return;
      }
      if (waiting.some((item) => !item.account)) {
        this.error = "Pick the account for every file.";
        return;
      }
      this.uploading = true;
      this.error = "";
      let failed = 0;
      let reviewUrl = "";
      for (const item of waiting) {
        if (item.file.size > MAX_BYTES) {
          failed += 1;
          continue;
        }
        item.status = "Uploading…";
        const answer = await this.send(item);
        if (answer.ok) {
          item.done = true;
          item.mappingHtml = "";
          item.status = `${answer.layout}: ${answer.rows} transaction${answer.rows === 1 ? "" : "s"}`;
          this.field("group").value = answer.group;
          reviewUrl = answer.review_url;
        } else {
          failed += 1;
          item.status = answer.message;
          if (answer.mappingHtml) {
            item.mappingHtml = answer.mappingHtml;
            await this.showMapping(item);
          }
        }
      }
      if (failed === 0) {
        window.location.assign(reviewUrl);
        return;
      }
      this.uploading = false;
      // Offered only once every file has had its turn.
      this.reviewUrl = reviewUrl;
      this.error = reviewUrl
        ? "Some files didn't upload. Fix them (or map their columns below) and upload again, or review the rest."
        : "No files uploaded. Fix them (or map their columns below) and upload again.";
    },

    async send(item) {
      const body = new FormData();
      body.append("account", item.account);
      body.append("file", item.file);
      body.append("group", this.field("group").value);
      body.append("panel", String(item.panel));
      if (item.mappingHtml) {
        this.appendMapping(body, item);
      }
      try {
        const response = await fetch(this.$root.dataset.fileUrl, {
          method: "POST",
          body,
          headers: { "X-CSRFToken": this.field("csrfmiddlewaretoken").value },
          credentials: "same-origin",
        });
        const data = await response.json();
        if (response.ok) {
          return { ok: true, ...data };
        }
        return { ok: false, message: data.errors.join(" "), mappingHtml: data.mapping_html || "" };
      } catch {
        return { ok: false, message: "Upload failed. Check your connection and try again." };
      }
    },

    // The CSP build of Alpine has no x-html, so the server's mapping form (our own escaped
    // template, no scripts) goes into the file's panel here, once the panel has rendered.
    async showMapping(item) {
      await this.$nextTick();
      this.panel(item).querySelector("[data-mapping-fields]").innerHTML = item.mappingHtml;
    },

    panel(item) {
      return this.$root.querySelector(`[data-panel="${item.panel}"]`);
    },

    // The mapping form's current values, read from the panel the server's HTML went into.
    appendMapping(body, item) {
      for (const control of this.panel(item).querySelectorAll("[name]")) {
        if ((control.type === "radio" || control.type === "checkbox") && !control.checked) {
          continue;
        }
        body.append(control.name, control.value);
      }
    },
  }));
});
