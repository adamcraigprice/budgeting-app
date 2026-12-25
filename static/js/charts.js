// The dashboard, trends and net worth charts. Each component fetches its numbers from an insights API view (amounts
// arrive as strings, worked out in Python) and only draws them; the tables under each chart show
// the same numbers without JS. Chart.js loads after Alpine, so drawing waits for the page load.
document.addEventListener("alpine:init", () => {
  // Category palette names (transactions.models.Color) in four shades, so categories that share
  // a colour still look different side by side. "none" is Uncategorized, "other" everything else.
  // The first two shades swap in the dark theme, so the lead shade stays bright on a dark card.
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

  // The theme's colours, read from app.css's tokens each time a chart draws. A token holds a
  // light-dark() pair, so it's resolved through an element's computed colour.
  function token(name) {
    const probe = document.createElement("span");
    probe.hidden = true;
    probe.style.color = `var(${name})`;
    document.body.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }

  function isDark() {
    const [r, g, b] = token("--surface").match(/\d+/g).map(Number);
    return (r + g + b) / 3 < 128;
  }

  function theme() {
    const dark = isDark();
    const text = token("--chart-text");
    const grid = token("--chart-grid");
    if (window.Chart) {
      window.Chart.defaults.color = text;
      window.Chart.defaults.borderColor = grid;
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) window.Chart.defaults.animation = false;
    }
    return {
      dark,
      surface: token("--surface"),
      income: token("--chart-income"),
      expenses: token("--chart-expenses"),
      net: token("--chart-net"),
    };
  }

  function colours(names, dark) {
    const used = {};
    return names.map((name) => {
      const shades = PALETTE[name] || PALETTE.slate;
      const ordered = dark && shades.length > 1 ? [shades[1], shades[0], ...shades.slice(2)] : shades;
      const count = used[name] || 0;
      used[name] = count + 1;
      return ordered[count % ordered.length];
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

  // The names beside horizontal bars. Chart.js cuts the start off one that doesn't fit, so a long
  // name is shortened at its end; pressing the bar still shows all of it.
  const nameAxis = {
    ticks: {
      callback(value) {
        const { ctx, width } = this.chart;
        ctx.font = window.Chart.helpers.toFont(this.options.ticks.font).string;
        const fits = (text) => ctx.measureText(text).width <= width * 0.4;
        let name = this.getLabelForValue(value);
        if (fits(name)) return name;
        while (name && !fits(`${name}…`)) name = name.slice(0, -1).trimEnd();
        return `${name}…`;
      },
    },
  };

  // Shared fetch-then-draw: `extra.config(data, colour)` returns the Chart.js config. The chart
  // and its data stay outside Alpine's reactive state, whose proxies Chart.js doesn't work with.
  // Charts redraw when the device switches between light and dark.
  function chartComponent(extra) {
    let chart = null;
    let data = null;
    const component = {
      async init() {
        if (!this.$refs.canvas) return;
        const response = await fetch(this.$el.dataset.url, { headers: { Accept: "application/json" } });
        if (!response.ok) return;
        data = await response.json();
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.draw());
        if (window.Chart) {
          this.draw();
        } else {
          window.addEventListener("load", () => this.draw(), { once: true });
        }
      },

      draw() {
        if (!data) return;
        if (chart) chart.destroy();
        chart = new window.Chart(this.$refs.canvas, this.config(data, theme()));
      },
    };
    // Copies getters as getters (spreading would freeze their values).
    return Object.defineProperties(component, Object.getOwnPropertyDescriptors(extra));
  }

  window.Alpine.data("categoryDonut", () =>
    chartComponent({
      config(data, colour) {
        // The table beside the donut is its legend: each row's swatch takes its slice's colour.
        const slices = colours(data.slices.map((slice) => slice.color), colour.dark);
        this.$root.querySelectorAll("[data-swatch]").forEach((swatch, index) => {
          swatch.style.backgroundColor = slices[index];
        });
        return {
          type: "doughnut",
          data: {
            labels: data.slices.map((slice) => slice.name),
            datasets: [
              {
                data: data.slices.map((slice) => Number(slice.amount)),
                backgroundColor: slices,
                borderColor: colour.surface,
              },
            ],
          },
          options: {
            maintainAspectRatio: false,
            plugins: {
              legend: { display: false },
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

      config(data, colour) {
        const stacked = this.style === "bar";
        const backgrounds = colours(data.series.map((series) => series.color), colour.dark);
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
            maintainAspectRatio: false,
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
      config(data, colour) {
        return {
          type: "bar",
          data: {
            labels: data.labels,
            datasets: [
              { label: "Income", data: numbers(data.income), backgroundColor: colour.income, order: 2 },
              { label: "Expenses", data: numbers(data.expenses), backgroundColor: colour.expenses, order: 2 },
              {
                label: "Net",
                type: "line",
                data: numbers(data.net),
                borderColor: colour.net,
                backgroundColor: colour.net,
                order: 1,
              },
            ],
          },
          options: {
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { y: { ...moneyAxis, beginAtZero: true } },
          },
        };
      },
    }),
  );
  // Net worth page: each account type as a stacked bar (debt below zero) and net worth as a line.
  window.Alpine.data("netWorthOverTime", () =>
    chartComponent({
      config(data, colour) {
        const backgrounds = colours(data.series.map((series) => series.color), colour.dark);
        return {
          type: "bar",
          data: {
            labels: data.labels,
            datasets: [
              {
                label: "Net worth",
                type: "line",
                data: data.net_worth.map((value) => (value === null ? null : Number(value))),
                borderColor: colour.net,
                backgroundColor: colour.net,
                order: 1,
              },
              ...data.series.map((series, index) => ({
                label: series.name,
                data: numbers(series.amounts),
                backgroundColor: backgrounds[index],
                stack: "types",
                order: 2,
              })),
            ],
          },
          options: {
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { x: { stacked: true }, y: { ...moneyAxis, stacked: true } },
          },
        };
      },
    }),
  );

  window.Alpine.data("allocationDonut", () =>
    chartComponent({
      config(data, colour) {
        return {
          type: "doughnut",
          data: {
            labels: data.parts.map((part) => part.name),
            datasets: [
              {
                data: data.parts.map((part) => Number(part.amount)),
                backgroundColor: colours(data.parts.map((part) => part.color), colour.dark),
                borderColor: colour.surface,
              },
            ],
          },
          options: {
            maintainAspectRatio: false,
            plugins: {
              legend: { position: window.innerWidth < 600 ? "bottom" : "right" },
              tooltip: {
                callbacks: {
                  label: (item) => {
                    const part = data.parts[item.dataIndex];
                    return `${part.name}: ${dollars(part.amount)} (${part.share}%)`;
                  },
                },
              },
            },
          },
        };
      },
    }),
  );
  // Trends page: spending to date each day, the projection to the month's end (dashed) and what
  // the monthly plan spends.
  window.Alpine.data("projection", () =>
    chartComponent({
      config(data, colour) {
        const amounts = (values) => values.map((value) => (value === null ? null : Number(value)));
        const datasets = [
          { label: "Spent to date", data: amounts(data.actual), borderColor: colour.expenses, backgroundColor: colour.expenses },
        ];
        if (data.is_current && data.ready) {
          datasets.push({
            label: "Projected",
            data: amounts(data.projected),
            borderColor: colour.expenses,
            backgroundColor: colour.expenses,
            borderDash: [6, 4],
            pointRadius: 0,
          });
        }
        if (data.planned !== null) {
          datasets.push({
            label: "Planned",
            data: data.labels.map(() => Number(data.planned)),
            borderColor: colour.net,
            backgroundColor: colour.net,
            borderDash: [2, 3],
            pointRadius: 0,
          });
        }
        return {
          type: "line",
          data: { labels: data.labels, datasets },
          options: {
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { y: { ...moneyAxis, beginAtZero: true } },
          },
        };
      },
    }),
  );

  // Trends page: each category last month and this month, as horizontal bars.
  window.Alpine.data("monthOverMonth", () =>
    chartComponent({
      config(data, colour) {
        return {
          type: "bar",
          data: {
            labels: data.rows.map((row) => row.name),
            datasets: [
              { label: data.previous_label, data: data.rows.map((row) => Number(row.last_month)), backgroundColor: colours(["slate"], colour.dark)[0] },
              { label: data.label, data: data.rows.map((row) => Number(row.this_month)), backgroundColor: colour.expenses },
            ],
          },
          options: {
            indexAxis: "y",
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { x: { ...moneyAxis, beginAtZero: true }, y: nameAxis },
          },
        };
      },
    }),
  );

  // Trends page: total spending each week; a week still going is drawn lighter.
  window.Alpine.data("weekOverWeek", () =>
    chartComponent({
      config(data, colour) {
        const last = data.amounts.length - 1;
        return {
          type: "bar",
          data: {
            labels: data.labels,
            datasets: [
              {
                label: "Spent",
                data: numbers(data.amounts),
                backgroundColor: data.amounts.map((_amount, index) =>
                  data.partial && index === last ? PALETTE.red[colour.dark ? 2 : 3] : colour.expenses,
                ),
              },
              // No average until the transactions cover a full week.
              ...(data.average === null ? [] : [{
                label: "Average week",
                type: "line",
                data: data.amounts.map(() => Number(data.average)),
                borderColor: colour.net,
                backgroundColor: colour.net,
                borderDash: [4, 4],
                pointRadius: 0,
              }]),
            ],
          },
          options: {
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: { tooltip: money },
            scales: { y: { ...moneyAxis, beginAtZero: true } },
          },
        };
      },
    }),
  );

  // Trends page: (income - spending) / income each month; a month with no income is a gap.
  window.Alpine.data("savingsRate", () =>
    chartComponent({
      config(data, colour) {
        return {
          type: "line",
          data: {
            labels: data.labels,
            datasets: [
              {
                label: "Savings rate",
                data: data.rates.map((value) => (value === null ? null : Number(value))),
                borderColor: colour.income,
                backgroundColor: colour.income,
              },
            ],
          },
          options: {
            maintainAspectRatio: false,
            plugins: { tooltip: { callbacks: { label: (item) => `Savings rate: ${item.raw}%` } } },
            scales: { y: { ticks: { callback: (value) => `${value}%` } } },
          },
        };
      },
    }),
  );

  // Trends page: the month's top merchants by spending, as horizontal bars.
  window.Alpine.data("topMerchants", () =>
    chartComponent({
      config(data, colour) {
        return {
          type: "bar",
          data: {
            labels: data.merchants.map((merchant) => merchant.name),
            datasets: [{ label: "Spent", data: data.merchants.map((merchant) => Number(merchant.amount)), backgroundColor: colour.expenses }],
          },
          options: {
            indexAxis: "y",
            maintainAspectRatio: false,
            plugins: {
              legend: { display: false },
              tooltip: {
                callbacks: {
                  label: (item) => {
                    const merchant = data.merchants[item.dataIndex];
                    const times = merchant.purchases === 1 ? "purchase" : "purchases";
                    return `${dollars(merchant.amount)} (${merchant.share}%), ${merchant.purchases} ${times}`;
                  },
                },
              },
            },
            scales: { x: { ...moneyAxis, beginAtZero: true }, y: nameAxis },
          },
        };
      },
    }),
  );
});
