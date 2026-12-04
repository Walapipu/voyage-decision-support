let modules;

function loadReka() {
  modules ??= Promise.all([
    import("https://esm.sh/vue@3.5.43?target=es2022"),
    import("https://esm.sh/@internationalized/date@3.10.0?target=es2022"),
    import("https://esm.sh/reka-ui@2.11.0?deps=vue@3.5.43,@internationalized/date@3.10.0&target=es2022"),
  ]);
  return modules;
}

export default function render({ data, parentElement, setTriggerValue }) {
  let cancelled = false;
  let app;
  const root = document.createElement("div");
  parentElement.replaceChildren(root);

  loadReka().then(([{ createApp, h }, { CalendarDate, parseDate }, reka]) => {
    if (cancelled || !root.isConnected) return;
    const {
      MonthPickerRoot, MonthPickerHeader, MonthPickerHeading, MonthPickerPrev, MonthPickerNext,
      MonthPickerGrid, MonthPickerGridBody, MonthPickerGridRow, MonthPickerCell, MonthPickerCellTrigger,
    } = reka;
    if (!MonthPickerRoot) return;

    const selected = data.period ? parseDate(data.period + "-01") : undefined;
    const children = (...elements) => ({ default: () => elements });
    // The view box is cropped to the stroke, so the chevron's ink meets the edge of the month grid.
    const chevron = d => h("svg", {
      class: "reka-month-chevron", viewBox: "8 4 8 16", width: 10, height: 20, fill: "none", stroke: "currentColor",
      "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
    }, [h("path", { d })]);
    const rows = (date) => Array.from({ length: 3 }, (_, row) =>
      h(MonthPickerGridRow, { key: row }, children(
        ...Array.from({ length: 4 }, (_, column) => {
          const month = date.set({ month: 4 * row + column + 1, day: 1 });
          // The cell takes its month as `date`; only the trigger inside takes `month`.
          return h(MonthPickerCell, { key: month.toString(), date: month }, children(
            h(MonthPickerCellTrigger, { class: "reka-month-cell", month }),
          ));
        }),
      )),
    );

    app = createApp({
      render: () => h(MonthPickerRoot, {
        defaultValue: selected,
        defaultPlaceholder: selected ?? new CalendarDate(data.initialYear, 1, 1),
        minValue: new CalendarDate(1, 1, 1),
        maxValue: new CalendarDate(9999, 12, 31),
        preventDeselect: true,
        calendarLabel: "Bunker price month",
        "onUpdate:modelValue": value => setTriggerValue("month", value.toString().slice(0, 7)),
      }, {
        default: ({ date }) => [
          h(MonthPickerHeader, { class: "reka-month-header" }, children(
            h(MonthPickerPrev, { "aria-label": "Previous year" }, children(chevron("m15 18-6-6 6-6"))),
            h(MonthPickerHeading, { class: "reka-month-year" }, children(String(date.year))),
            h(MonthPickerNext, { "aria-label": "Next year" }, children(chevron("m9 18 6-6-6-6"))),
          )),
          h(MonthPickerGrid, { class: "reka-month-grid" }, children(
            h(MonthPickerGridBody, {}, children(...rows(date))),
          )),
        ],
      }),
    });
    app.mount(root);
    if (root.querySelectorAll("[data-reka-month-picker-cell-trigger]").length === 12) {
      root.classList.add("reka-month-ready");
    } else {
      app.unmount();
      app = undefined;
    }
  }).catch(() => {
    // A blocked CDN or an unavailable module leaves the native calendar visible.
    root.replaceChildren();
  });

  return () => {
    cancelled = true;
    if (app) app.unmount();
  };
}
