import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type { EChartsOption } from "echarts";
import { Card } from "../ui/Card";

interface EChartCardProps {
  title: string;
  subtitle?: string;
  option: EChartsOption;
  height?: number;
  empty?: boolean;
  emptyText?: string;
  extra?: React.ReactNode;
}

/** Responsive ECharts wrapper that disposes the chart instance strictly on unmount (AGENTS.md §5). */
export function EChartCard({
  title,
  subtitle,
  option,
  height = 260,
  empty = false,
  emptyText = "暂无统计数据",
  extra,
}: EChartCardProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || empty) {
      if (chartRef.current) {
        chartRef.current.dispose();
        chartRef.current = null;
      }
      return;
    }

    const chart = echarts.init(el);
    chartRef.current = chart;
    chart.setOption(option, true);

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, [empty]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (chartRef.current && !empty) {
      chartRef.current.setOption(option, true);
    }
  }, [option, empty]);

  return (
    <Card className="flex flex-col p-5">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div>
          <h3 className="m-0 text-[15px] font-semibold text-slate-900">{title}</h3>
          {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
        </div>
        {extra}
      </div>
      {empty ? (
        <div
          className="flex items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50/60 text-xs text-slate-400"
          style={{ height }}
        >
          {emptyText}
        </div>
      ) : (
        <div ref={containerRef} style={{ width: "100%", height }} />
      )}
    </Card>
  );
}
