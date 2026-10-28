// The Scenarios page: each change shows only the fields its kind uses. Without JS every field
// shows, with hints saying which changes use it, so the page still works.
document.addEventListener("alpine:init", () => {
  const USES = {
    category: ["set", "cut", "habit", "add_expense", "one_off"],
    amount: ["set", "add_expense", "one_off", "add_income", "change_income"],
    per: ["set"],
    percent: ["cut"],
    times: ["habit"],
    cost: ["habit"],
    frequency: ["add_expense", "add_income"],
    basis: ["add_income"],
    start: ["add_expense", "one_off", "cancel_expense", "add_income", "change_income"],
    end: ["add_expense", "add_income", "change_income"],
    expense: ["cancel_expense"],
    income: ["change_income"],
  };

  window.Alpine.data("scenarioLever", () => ({
    kind: "",

    init() {
      this.pick();
    },

    pick() {
      const select = this.$root.querySelector("select[name$='-kind']");
      this.kind = select ? select.value : "";
    },

    uses(name) {
      return USES[name].includes(this.kind);
    },

    get showCategory() { return this.uses("category"); },
    get showAmount() { return this.uses("amount"); },
    get showPer() { return this.uses("per"); },
    get showPercent() { return this.uses("percent"); },
    get showTimes() { return this.uses("times"); },
    get showCost() { return this.uses("cost"); },
    get showFrequency() { return this.uses("frequency"); },
    get showBasis() { return this.uses("basis"); },
    get showStart() { return this.uses("start"); },
    get showEnd() { return this.uses("end"); },
    get showExpense() { return this.uses("expense"); },
    get showIncome() { return this.uses("income"); },
  }));
});
