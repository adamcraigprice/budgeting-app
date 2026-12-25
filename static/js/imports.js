// Statement intake: drop, pick or paste statements, see what each one is and which account it
// belongs to, then send them one per request (Vercel caps a request body at 4.5 MB) into one
// review. Reading a file (data-check-url) saves nothing; a layout we haven't seen comes back
// with its guessed columns, which can be changed here before it's sent. Without this script the
// form uploads a single file.
(() => {
  // On its own pages this script loads before Alpine; for a drop on another page (drop.js),
  // after it has started.
  if (window.Alpine) register();
  else document.addEventListener("alpine:init", register);
})();

function register() {
  const MAX_BYTES = 4 * 1024 * 1024;
  const NEW = "new";
  const SIGNED_OUT =
    "You've been signed out. Sign in in another tab, then try again: your files are still here.";
  let panels = 0;

  function plural(count, word) {
    return `${count.toLocaleString("en-CA")} ${word}${count === 1 ? "" : "s"}`;
  }

  window.Alpine.data("importUpload", () => ({
    files: [],
    accounts: [],
    over: false,
    pasting: false,
    pasted: "",
    uploading: false,
    error: "",
    reviewUrl: "",

    init() {
      this.accounts = JSON.parse(this.$root.querySelector("script[type]").textContent);
      this.field("file").multiple = true;
      this.field("file").classList.add("visually-hidden");
      // Checked here instead: the browser would refuse a form whose file field is empty again.
      this.$root.noValidate = true;
      // Files dropped on another page (drop.js) wait here until this form is on the page.
      const dropped = window.copiaDropped || [];
      window.copiaDropped = [];
      this.add(dropped);
    },

    field(name) {
      return this.$root.querySelector(`[name="${name}"]`);
    },

    get empty() {
      return this.files.length === 0;
    },

    get reading() {
      return this.files.some((item) => item.state === "reading");
    },

    get blocked() {
      return this.empty || this.reading || this.uploading;
    },

    get buttonText() {
      if (this.uploading) {
        return "Adding to the review…";
      }
      const rows = this.files
        .filter((item) => item.state === "ready")
        .reduce((total, item) => total + item.found.rows, 0);
      return rows ? `Review ${plural(rows, "transaction")}` : "Review";
    },

    // Dropped on the page around this form, or on a page whose dialog holds it.
    addDropped(event) {
      this.add(event.detail);
    },

    dragOver() {
      this.over = true;
    },

    dragLeave() {
      this.over = false;
    },

    drop(event) {
      this.over = false;
      this.add(event.dataTransfer.files);
    },

    picked() {
      this.add(this.field("file").files);
      // The files live in the list now, so the same one can be picked again.
      this.field("file").value = "";
    },

    togglePaste() {
      this.pasting = !this.pasting;
    },

    // The box keeps its text until it has been read, so a mistake can be fixed and sent again.
    async addPasted() {
      if (!this.pasted.trim()) {
        return;
      }
      this.files = this.files.filter((item) => !(item.pasted && item.state === "failed"));
      const text = this.pasted;
      const file = new File([text], "Pasted rows.txt", { type: "text/plain" });
      const [item] = await this.add([file], true);
      if (item.state === "ready" && this.pasted === text) {
        this.pasted = "";
        this.pasting = false;
        this.reveal(item);
      }
    },

    // Resolves with the new items once each has been read.
    async add(files, pasted = false) {
      this.error = "";
      const added = [];
      for (const file of files) {
        panels += 1;
        this.files.push({
          key: `${panels}-${file.name}`,
          panel: panels,
          file,
          name: file.name,
          state: "reading",
          message: "",
          found: { rows: 0, examples: [] },
          account: "",
          reason: "",
          sure: false,
          newName: "",
          newType: "chequing",
          newCurrency: "CAD",
          newInstitution: "",
          mapped: false,
          editing: false,
          pasted,
        });
        added.push(this.files[this.files.length - 1]);
      }
      if (added.length === 0) return added;
      const read = Promise.all(added.map((item) => this.read(item)));
      this.reveal(added[0]);
      await read;
      this.reveal(added[0]);
      return added;
    },

    // On a phone the list starts below the screen: brings the file and the button under it into
    // view, and does nothing when they already are.
    async reveal(item) {
      await this.$nextTick();
      // x-show shows things a moment later, and they count in where the button ends up.
      await new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
      const card = this.$root.querySelector(`[data-file="${item.panel}"]`);
      if (!card) return;
      this.$root.querySelector("[data-actions]").scrollIntoView({ block: "nearest" });
      card.scrollIntoView({ block: card.getBoundingClientRect().top < 0 ? "start" : "nearest" });
    },

    remove(item) {
      this.files = this.files.filter((each) => each.key !== item.key);
    },

    async read(item) {
      if (item.file.size > MAX_BYTES) {
        item.state = "failed";
        item.message = "Too big: statement files can be at most 4 MB.";
        return;
      }
      const answer = await this.post(this.$root.dataset.checkUrl, item);
      if (!answer.ok) {
        item.state = "failed";
        item.message = answer.message;
        return;
      }
      this.show(item, answer);
      item.account = answer.account;
      item.reason = answer.reason;
      item.sure = answer.sure;
      const fresh = answer.new_account;
      if (fresh) {
        item.newName = this.freshName(item, fresh, answer.last4);
        item.newType = fresh.type;
        item.newCurrency = fresh.currency;
        item.newInstitution = fresh.institution_name;
      }
      if (fresh && answer.opens_new) {
        item.account = NEW;
      }
      if (answer.mapping_html) {
        item.mapped = true;
        item.editing = answer.rows === 0;
        // The CSP build of Alpine has no x-html, so the server's mapping form (our own escaped
        // template, no scripts) goes into the file's panel here, once the panel has rendered.
        await this.$nextTick();
        this.panel(item).innerHTML = answer.mapping_html;
      }
    },

    // A second new account at the same bank gets a name of its own: its last 4 digits, else its
    // currency.
    freshName(item, fresh, last4) {
      const others = this.files.filter(
        (each) => each.key !== item.key && fresh.name && each.newName === fresh.name,
      );
      if (others.some((each) => each.found.last4 && last4 && each.found.last4 !== last4)) {
        return `${fresh.name} ${last4}`;
      }
      if (others.some((each) => each.newCurrency !== fresh.currency)) {
        return `${fresh.name} ${fresh.currency}`;
      }
      return fresh.name;
    },

    show(item, answer) {
      item.found = answer;
      item.state = "ready";
      item.message = "";
    },

    // Every change to the columns reads the file again, so the examples always tell the truth.
    async reread(item) {
      const answer = await this.post(this.$root.dataset.checkUrl, item);
      if (answer.ok) {
        this.show(item, answer);
      } else {
        item.message = answer.message;
      }
    },

    toggleColumns(item) {
      item.editing = !item.editing;
    },

    // Money in and out are the wrong way round: flip the one amount column's sign, or swap the
    // two columns.
    swap(item) {
      const control = (name) => this.panel(item).querySelector(`[name="map-${name}"]`);
      const style = control("amount_style");
      if (style.value === "debit_credit") {
        const [debit, credit] = [control("debit_column"), control("credit_column")];
        [debit.value, credit.value] = [credit.value, debit.value];
      } else {
        style.value = style.value === "negative_out" ? "positive_out" : "negative_out";
      }
      this.reread(item);
    },

    accountPicked() {
      this.error = "";
    },

    picksNew(item) {
      return item.account === NEW;
    },

    summary(item) {
      if (item.state === "reading") {
        return "Reading…";
      }
      if (item.state === "sending") {
        return "Adding to the review…";
      }
      const found = item.found;
      const kind = found.activity ? "activity row" : "transaction";
      return [found.label, plural(found.rows, kind), found.dates].filter(Boolean).join(" · ");
    },

    totals(item) {
      const found = item.found;
      const parts = [];
      if (found.money_out) {
        parts.push(`${found.money_out} out`, `${found.money_in} in`);
      }
      if (found.balance) {
        parts.push(`closing balance ${found.balance}`);
      }
      return parts.join(" · ");
    },

    async upload() {
      const waiting = this.files.filter((item) => item.state === "ready");
      if (waiting.length === 0) {
        this.error = this.empty ? "Add at least one statement first." : "None of these can be read.";
        return;
      }
      const unpicked = waiting.find((item) => !item.account);
      if (unpicked) {
        this.error = `Pick the account ${unpicked.name} goes into.`;
        // After the message is on the page, so it can't cover the list it's about.
        await this.$nextTick();
        const list = this.$root.querySelector(`[data-account="${unpicked.panel}"]`);
        list.focus();
        list.scrollIntoView({ block: "center" });
        return;
      }
      if (waiting.some((item) => item.account === NEW && !item.newName.trim())) {
        this.error = "Name the new account.";
        return;
      }
      this.uploading = true;
      this.error = "";
      let failed = this.files.filter((item) => item.state === "failed").length;
      for (const item of waiting) {
        item.state = "sending";
        const answer = await this.post(this.$root.dataset.fileUrl, item, true);
        if (!answer.ok) {
          failed += 1;
          item.state = "ready";
          item.message = answer.message;
          continue;
        }
        item.state = "done";
        this.field("group").value = answer.group;
        this.reviewUrl = answer.review_url;
        this.useNewAccount(item, answer.account);
      }
      if (failed === 0) {
        window.location.assign(this.reviewUrl);
        return;
      }
      this.uploading = false;
      this.error = this.reviewUrl
        ? "Some files didn't make it. Fix or remove them and carry on, or review the rest."
        : "Nothing was added. Fix the files above, or remove them and try again.";
    },

    // The same new account: the files' own numbers don't differ, and the rest is the same.
    sameNew(a, b) {
      if (a.found.last4 && b.found.last4 && a.found.last4 !== b.found.last4) {
        return false;
      }
      const fields = ["newName", "newType", "newCurrency", "newInstitution"];
      return fields.every((name) => a[name].trim() === b[name].trim());
    },

    // Two statements of one new account open it once: the rest go into the one just opened.
    useNewAccount(sent, account) {
      if (sent.account !== NEW) {
        return;
      }
      for (const item of this.files) {
        if (item.state === "ready" && item.account === NEW && this.sameNew(item, sent)) {
          this.accounts.push({ id: account.id, name: account.name });
          item.account = account.id;
        }
      }
    },

    async post(url, item, saving = false) {
      const body = new FormData();
      body.append("file", item.file);
      body.append("panel", String(item.panel));
      if (item.pasted) {
        body.append("pasted", "1");
      }
      if (saving) {
        body.append("group", this.field("group").value);
        if (item.account === NEW) {
          body.append("new_name", item.newName.trim());
          body.append("new_type", item.newType);
          body.append("new_currency", item.newCurrency);
          body.append("new_institution", item.newInstitution);
        } else {
          body.append("account", item.account);
        }
      }
      if (item.mapped) {
        for (const control of this.panel(item).querySelectorAll("[name]")) {
          body.append(control.name, control.value);
        }
      }
      try {
        const response = await fetch(url, {
          method: "POST",
          body,
          headers: { "X-CSRFToken": this.field("csrfmiddlewaretoken").value },
          credentials: "same-origin",
        });
        if (response.redirected) {
          return { ok: false, message: SIGNED_OUT };
        }
        if (response.status === 403) {
          return { ok: false, message: "This page is out of date. Refresh it and try again." };
        }
        const data = await response.json();
        return response.ok ? { ok: true, ...data } : { ok: false, message: data.errors.join(" ") };
      } catch {
        return { ok: false, message: "That didn't go through. Check your connection and try again." };
      }
    },

    panel(item) {
      return this.$root.querySelector(`[data-panel="${item.panel}"]`);
    },
  }));

  // The review: its button says how many rows are ticked, across every file and folded group,
  // and a category picked for a merchant goes on its other rows too.
  window.Alpine.data("importReview", () => ({
    ticked: 0,
    balances: 0,

    init() {
      // Rows whose category the user picked, and rows that took it from one of those.
      this.picked = new Set();
      this.follows = new Map();
      this.count();
      document.addEventListener("htmx:afterSettle", () => this.fillIn());
    },

    // The AI answers while the review is being worked on: its rows go in one by one, except
    // where a category was picked (or is being picked) already. Ticks are never touched.
    async fillIn() {
      const notice = document.querySelector(".ai-run[data-suggested]");
      if (!notice) return;
      const url = notice.dataset.suggested;
      delete notice.dataset.suggested; // once for each answer
      try {
        const response = await fetch(url, { credentials: "same-origin" });
        if (!response.ok || response.redirected) throw new Error(response.status);
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        page.querySelectorAll("tr").forEach((row) => this.suggest(row));
      } catch {
        notice.querySelector(".message").textContent =
          "The AI's suggestions couldn't be shown. Carry on without them, or refresh the page to see them, which starts your changes here over.";
      }
    },

    suggest(row) {
      const name = row.querySelector('select[name^="category_"]').name;
      const list = this.$root.querySelector(`select[name="${name}"]`);
      if (!list || this.picked.has(list) || this.follows.has(list)) return;
      if (list === document.activeElement) return;
      const mine = list.closest("tr");
      mine.querySelector(".c-category").replaceWith(row.querySelector(".c-category"));
      // A tidier name comes with its own tick, unless the row has one already.
      const what = mine.querySelector(".c-what");
      if (!what.querySelector("input")) what.replaceWith(row.querySelector(".c-what"));
    },

    changed(event) {
      this.count();
      if (event.target.name.startsWith("category_")) this.pick(event.target);
    },

    // A row picked on its own keeps its category. One that had followed another is an exception,
    // so the rest stay as they are.
    pick(list) {
      this.picked.add(list);
      if (this.follows.delete(list)) return;
      const merchant = list.closest("tr").dataset.merchant;
      if (!merchant) return;
      const same = [...this.$root.querySelectorAll('select[name^="category_"]')].filter(
        (other) =>
          other.closest("tr").dataset.merchant === merchant &&
          !this.picked.has(other) &&
          (this.follows.get(other) === list || other.selectedOptions[0]?.defaultSelected),
      );
      for (const other of same) {
        other.value = list.value;
        this.follows.set(other, list);
      }
      this.say(list, same.length);
    },

    say(list, count) {
      const cell = list.parentElement;
      let note = cell.querySelector("[data-followed]");
      if (!note && !count) return;
      if (!note) {
        note = document.createElement("small");
        note.dataset.followed = "";
        note.setAttribute("role", "status");
        list.after(note);
      }
      note.textContent = count ? `Also on ${plural(count, "other row")} from this merchant` : "";
    },

    count() {
      const boxes = 'input[type="checkbox"][name^="include_"], input[type="checkbox"][name^="activity_"]';
      this.ticked = this.checked(boxes);
      const typed = [...this.$root.querySelectorAll(".review-balance")].filter((each) => {
        const tick = each.querySelector('input[type="checkbox"]');
        return tick ? tick.checked : each.querySelector('input[type="number"]').value;
      });
      this.balances = typed.length;
    },

    // Typing a balance is asking to save it; clearing it isn't.
    typedBalance(event) {
      const tick = event.target.closest(".review-balance").querySelector('input[type="checkbox"]');
      if (tick) tick.checked = event.target.value !== "";
      this.count();
    },

    checked(boxes) {
      return [...this.$root.querySelectorAll(boxes)].filter((box) => box.checked).length;
    },

    get buttonText() {
      if (this.ticked) return `Import ${plural(this.ticked, "row")}`;
      return this.balances ? `Save ${plural(this.balances, "balance")}` : "Finish without importing";
    },
  }));
}
