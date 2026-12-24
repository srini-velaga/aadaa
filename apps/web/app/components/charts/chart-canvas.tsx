"use client";

import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import type { EChartsType } from "echarts/core";
import { TEXT, type ChartRow, type ChartView } from "./charts-views";

const PAGE_STEP = 10;

/** Built with textContent because names can come from user data. */
function tooltipContent(row: ChartRow, columns: readonly string[]) {
  const root = document.createElement("div");
  root.className = "tabular-nums";
  const title = document.createElement("div");
  title.textContent = row.label;
  root.style.cssText =
    "max-width:220px;white-space:normal;overflow-wrap:anywhere";
  title.style.fontWeight = "600";
  root.append(title);
  row.cells.forEach((cell, index) => {
    const line = document.createElement("div");
    const value = document.createElement("strong");
    value.textContent = cell;
    line.append(value, ` ${columns[index]}`);
    root.append(line);
  });
  return root;
}

function moveIndex(
  key: string,
  index: number,
  last: number,
  layout: ChartView["layout"],
): number | null {
  // Time runs left to right. Ranked rows run top to bottom.
  const next = layout === "time" ? "ArrowUp" : "ArrowDown";
  const previous = layout === "time" ? "ArrowDown" : "ArrowUp";
  const nextPage = layout === "time" ? "PageUp" : "PageDown";
  const previousPage = layout === "time" ? "PageDown" : "PageUp";
  switch (key) {
    case "ArrowRight":
    case next:
      return Math.min(index + 1, last);
    case "ArrowLeft":
    case previous:
      return Math.max(index - 1, 0);
    case nextPage:
      return Math.min(index + PAGE_STEP, last);
    case previousPage:
      return Math.max(index - PAGE_STEP, 0);
    case "Home":
      return 0;
    case "End":
      return last;
    default:
      return null;
  }
}

/**
 * Draws a view with ECharts. The wrapper is a slider over the rows, so arrow
 * keys show the same tooltip as a pointer and screen readers hear the values.
 */
export function ChartCanvas({
  view,
  label,
  describedBy,
  onError,
}: {
  view: ChartView;
  label: string;
  describedBy: string;
  onError: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [chart, setChart] = useState<EChartsType | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [tipVisible, setTipVisible] = useState(false);

  const last = view.rows.length - 1;
  const start = view.layout === "time" ? last : 0;
  const index = Math.min(selected ?? start, last);
  const row = view.rows[index];

  const reportError = useEffectEvent(onError);

  useEffect(() => {
    let active = true;
    let instance: EChartsType | null = null;
    let observer: ResizeObserver | null = null;
    // ECharts caches text widths. Wait for the face before its first measurement.
    Promise.all([import("./echarts-runtime"), document.fonts.ready]).then(
      ([{ echarts }]) => {
        if (!active || !host.current) return;
        const created = echarts.init(host.current, null, { renderer: "svg" });
        instance = created;
        observer = new ResizeObserver(() => created.resize());
        observer.observe(host.current);
        setChart(created);
      },
      () => {
        if (active) reportError();
      },
    );
    return () => {
      active = false;
      observer?.disconnect();
      instance?.dispose();
    };
  }, []);

  useEffect(() => {
    if (!chart || chart.isDisposed()) return;
    const { fontFamily } = getComputedStyle(chart.getDom());
    chart.setOption(
      {
        ...view.option,
        textStyle: { ...TEXT, fontFamily },
        tooltip: {
          ...view.option.tooltip,
          formatter: (params: { dataIndex: number }[]) =>
            tooltipContent(view.rows[params[0].dataIndex], view.columns),
        },
      },
      { notMerge: true },
    );
    chart.resize();
  }, [chart, view]);

  useEffect(() => {
    if (!chart || chart.isDisposed()) return;
    if (!tipVisible) {
      chart.dispatchAction({ type: "hideTip" });
      return;
    }
    // A position works for rows without a value, which a data index does not.
    const point =
      view.layout === "time"
        ? {
            x: chart.convertToPixel({ xAxisIndex: 0 }, index),
            y: chart.getHeight() / 2,
          }
        : {
            // The zero line is always inside the plot, however narrow it is.
            x: chart.convertToPixel({ xAxisIndex: 0 }, 0),
            y: chart.convertToPixel({ yAxisIndex: 0 }, index),
          };
    chart.dispatchAction({ type: "showTip", ...point });
  }, [chart, view, index, tipVisible]);

  function handleKeyDown(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === "Escape") {
      setTipVisible(false);
      return;
    }
    const target = moveIndex(event.key, index, last, view.layout);
    if (target === null) return;
    event.preventDefault();
    setSelected(target);
    setTipVisible(true);
  }

  return (
    <div
      role="slider"
      tabIndex={0}
      aria-label={label}
      aria-describedby={describedBy}
      aria-orientation={view.layout === "time" ? "horizontal" : "vertical"}
      aria-valuemin={1}
      aria-valuemax={last + 1}
      aria-valuenow={index + 1}
      aria-valuetext={`${row.label}: ${view.columns
        .map((column, cell) => `${column} ${row.cells[cell]}`)
        .join(", ")}`}
      onKeyDown={handleKeyDown}
      onFocus={(event) =>
        setTipVisible(event.currentTarget.matches(":focus-visible"))
      }
      onBlur={() => setTipVisible(false)}
      className="mt-4 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
    >
      <div
        ref={host}
        aria-hidden="true"
        style={{ height: view.height }}
        className="w-full min-w-0"
      />
    </div>
  );
}
