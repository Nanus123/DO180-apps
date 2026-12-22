import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";

// Colour-blind-checked categorical order; dark values are separate steps of the same hues.
export const PALETTE = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
};

export const currentTheme = () => document.documentElement.dataset.theme || "light";

export function useTheme() {
  const [theme, setTheme] = useState(currentTheme);
  useEffect(() => {
    const observer = new MutationObserver(() => setTheme(currentTheme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);
  return theme;
}

function base(theme) {
  const dark = theme === "dark";
  const ink = dark ? "#9c9c9c" : "#666666";
  const grid = dark ? "#2b3040" : "#e7e7ec";
  const axis = {
    axisLine: { lineStyle: { color: dark ? "#474747" : "#c2c2c2" } },
    axisTick: { show: false },
    axisLabel: { color: ink },
    splitLine: { lineStyle: { color: grid } },
  };
  return {
    color: PALETTE[theme],
    backgroundColor: "transparent",
    textStyle: { fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif", color: ink },
    categoryAxis: axis,
    valueAxis: axis,
    legend: { textStyle: { color: ink }, itemWidth: 12, itemHeight: 8 },
    tooltip: {
      backgroundColor: dark ? "#1d212c" : "#ffffff",
      borderColor: grid,
      textStyle: { color: dark ? "#efefef" : "#191919", fontSize: 12 },
    },
  };
}

export default function Chart({ option, height = 280 }) {
  const ref = useRef(null);
  const chart = useRef(null);
  const theme = useTheme();

  useEffect(() => {
    echarts.registerTheme(`app-${theme}`, base(theme));
    chart.current = echarts.init(ref.current, `app-${theme}`);
    const observer = new ResizeObserver(() => chart.current?.resize());
    observer.observe(ref.current);
    return () => { observer.disconnect(); chart.current.dispose(); };
  }, [theme]);

  useEffect(() => { chart.current?.setOption(option, true); }, [option, theme]);

  return <div ref={ref} style={{ width: "100%", height }} />;
}

export function donut(data, formatter) {
  const surface = currentTheme() === "dark" ? "#161922" : "#ffffff";
  return {
    tooltip: { trigger: "item", valueFormatter: formatter },
    legend: { orient: "vertical", right: 0, top: "center" },
    series: [{
      type: "pie", radius: ["58%", "82%"], center: ["32%", "50%"], label: { show: false },
      itemStyle: { borderColor: surface, borderWidth: 2, borderRadius: 4 }, data,
    }],
  };
}
