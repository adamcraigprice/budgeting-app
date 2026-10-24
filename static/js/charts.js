// The dashboard charts. Each component fetches its numbers from an insights API view (amounts
// arrive as strings, worked out in Python) and only draws them; the tables under each chart show
// the same numbers without JS. Chart.js loads after Alpine, so drawing waits for the page load.
document.addEventListener("alpine:init", () => {
  // Category palette names (transactions.models.Color) in four shades, so categories that share
  // a colour still look different side by side. "none" is Uncategorized, "other" everything else.
  const PALETTE = {
    slate: ["#64748b", "#94a3b8", "#334155", "#cbd5e1"],
    red: ["#dc2626", "#f87171", "#991b1b", "#fca5a5"],
    orange: ["#ea580c", "#fb923c", "#9a3412", "#fdba74"],
    amber: ["#d97706", "#fbbf24", "#92400e", "#fcd34d"],
    green: ["#16a34a", "#4ade80", "#166534", "#86efac"],
    teal: ["#0d9488", "#2dd4bf", "#115e59", "#5eead4"],
    blue: ["#2563eb", "#60a5fa", "#1e40af", "#93c5fd"],
    indigo: ["#4f46e5", "#818cf8", "#3730a3", "#a5b4fc"],
    purple: ["#9333ea", "#c084fc", "#6b21a8", "#d8b4fe"],
    pink: ["#db2777", "#f472b6", "#9d174d", "#f9a8d4"],
    none: ["#a1a1aa"],
    other: ["#d4d4d8"],
  };
  const INCOME = PALETTE.green[0];
  const EXPENSES = PALETTE.red[0];
  const NET = PALETTE.slate[2];

  function colours(names) {
    const used = {};
    return names.map((name) => {
      const shades = PALETTE[name] || PALETTE.slate;
      const count = used[name] || 0;
      used[name] = count + 1;
      return shades[count % shades.length];
    });
  }

  function dollars(value) {
    return Number(value).toLocaleString("en-CA", { style: "currency", currency: "CAD" });
  }

  function numbers(amounts) {
    return amounts.map(Number);
  }

  const money = { callbacks: { label: (item) => `${item.dataset.label || item.label}: ${dollars(item.raw)}` } };
  const moneyAxis = { ticks: { callback: (value) => dollars(value) } };

  // Shared fetch-then-draw: `extra.config(data)` returns the Chart.js config. The chart and its
  // data stay outside Alpine's reactive state, whose proxies Chart.js doesn't work with.
  function chartComponent(extra) {
    let chart = null;
    let data = null;
    const component = {
      async init() {
        if (!this.$refs.canvas) return;
        const response = await fetch(this.$el.dataset.url, { headers: { Accept: "application/json" } });
        if (!response.ok) return;
        data = await response.json();
        if (window.Chart) {
          this.draw();
        } else {
          window.addEventListener("load", () => this.draw(), { once: true });
        }
      },

      draw() {
        if (!data) return;
        if (chart) chart.destroy();
        chart = new window.Chart(this.$refs.canvas, this.config(data));
      },
    };
    // Copies getters as getters (spreading would freeze their values).
    return Object.defineProperties(component, Object.getOwnPropertyDescriptors(extra));
  }

  window.Alpine.data("categoryDonut", () =>
    chartComponent({
      config(data) {
        return {
          type: "doughnut",
          data: {
            labels: data.slices.map((slice) => slice.name),
            datasets: [
              {
                data: data.slices.map((slice) => Number(slice.amount)),
                backgroundColor: colours(data.slices.map((slice) => slice.color)),
              },
            ],
          },
          options: {
            aspectRatio: 2,
            plugins: {
              legend: { position: "right" },
              tooltip: {
                callbacks: {
                  label: (item) => {
                    const slice = data.slices[item.dataIndex];
                    return `${slice.name}: ${dollars(slice.amount)} (${slice.share}%)`;
                  },
                },
              },
            },
          },
        };
      },
    }),
  );

  window.Alpine.data("spendingOverTime", () =>
    chartComponent({
      style: "line",

      get isLine() {
        return this.style === "line";
      },

      get isStacked() {
        return this.style === "bar";
      },

      showLine() {
        this.style = "line";
        this.draw();
      },

      showStacked() {
        this.style = "bar";
        this.draw();
      },

      config(data) {
        const stacked = this.style === "bar";
        const backgrounds = colours(data.series.map((series) => series.color));
        return {
          type: this.style,
          data: {
            labels: data.labels,
            datasets: data.series.map((series, index) => ({
              label: series.name,
              data: numbers(series.amounts),
              backgroundColor: backgrounds[index],
              borderColor: backgrounds[index],
              cubicInterpolationMode: "monotone", // curves never overshoot the real amounts
            })),
          },
          options: {
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { x: { stacked }, y: { ...moneyAxis, stacked, beginAtZero: true } },
          },
        };
      },
    }),
  );

  window.Alpine.data("incomeExpenses", () =>
    chartComponent({
      config(data) {
        return {
          type: "bar",
          data: {
            labels: data.labels,
            datasets: [
              { label: "Income", data: numbers(data.income), backgroundColor: INCOME, order: 2 },
              { label: "Expenses", data: numbers(data.expenses), backgroundColor: EXPENSES, order: 2 },
              {
                label: "Net",
                type: "line",
                data: numbers(data.net),
                borderColor: NET,
                backgroundColor: NET,
                order: 1,
              },
            ],
          },
          options: {
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { y: { ...moneyAxis, beginAtZero: true } },
          },
        };
      },
    }),
  );
});
