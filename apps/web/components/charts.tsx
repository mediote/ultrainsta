"use client";

import { useEffect, useRef, useState } from "react";

export type Series = { key: string; label: string; color: string };
export type ChartRow = { day: string; values: Record<string, number | null> };

const HEIGHT = 180;
const BASE_MARGIN = { top: 10, right: 10, bottom: 22 };
const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });

export function shortDay(day: string): string {
  const [, month, date] = day.split("-");
  return `${date}/${month}`;
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

function niceMax(value: number, integer: boolean): number {
  if (value <= 0) return integer ? 4 : 1;
  if (integer && value <= 4) return 4;
  const power = 10 ** Math.floor(Math.log10(value));
  // Em contagens, o teto precisa ser par: o rótulo do meio do eixo não pode ser "2,5".
  for (const step of [1, 2, 4, 5, 10]) if (step * power >= value && !(integer && (step * power) % 2)) return step * power;
  return 10 * power;
}

/** Barra com o topo arredondado e a base reta. */
function column(x: number, y: number, width: number, height: number, rounded: boolean): string {
  const r = rounded ? Math.min(4, width / 2, height) : 0;
  return `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {series.map((s) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 rounded-[3px]" style={{ background: s.color }} />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

export function Chart({
  title,
  rows: input,
  series,
  mode,
  integer = true,
  format = (value) => number.format(value),
}: {
  title: string;
  rows: ChartRow[];
  series: Series[];
  mode: "grouped" | "stacked" | "line";
  integer?: boolean;
  format?: (value: number) => string;
}) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  // Barras: desfecho ausente num dia é zero. Um null explícito é "sem dado" e continua assim na dica e na tabela.
  const missing = mode === "line" ? null : 0;
  const rows: ChartRow[] = input.map((row) => ({ day: row.day, values: Object.fromEntries(series.map((s) => [s.key, row.values[s.key] === undefined ? missing : row.values[s.key]])) }));
  const known = rows.flatMap((row) => series.map((s) => row.values[s.key]).filter((v): v is number => v !== null));
  const hasData = mode === "line" ? known.length > 0 : known.some((v) => v > 0);

  let low = 0;
  let high = 1;
  if (mode === "line" && known.length) {
    const min = Math.min(...known);
    const max = Math.max(...known);
    // Passo redondo: os três rótulos do eixo saem em números limpos.
    const step = niceMax(Math.max(1, (max - min) / 2), true);
    low = Math.max(0, Math.floor((min - step * 0.1) / step) * step);
    high = Math.max(low + 2 * step, Math.ceil((max + step * 0.1) / step) * step);
    if (((high - low) / step) % 2) high += step;
  } else {
    const peak =
      mode === "stacked"
        ? Math.max(0, ...rows.map((row) => series.reduce((sum, s) => sum + (row.values[s.key] ?? 0), 0)))
        : Math.max(0, ...known);
    high = niceMax(peak, integer);
  }
  const ticks = [low, (low + high) / 2, high];
  // Notação compacta só quando os rótulos continuam distintos nela (eixo aproximado em torno de 250 mil não serve).
  const tick = (value: number) => (high >= 100_000 && (high - low) / 2 >= 1000 ? compact.format(value) : format(value));
  const MARGIN = { ...BASE_MARGIN, left: Math.max(...ticks.map((value) => tick(value).length)) * 6.5 + 14 };
  const innerW = Math.max(0, width - MARGIN.left - MARGIN.right);
  const innerH = HEIGHT - MARGIN.top - MARGIN.bottom;
  const band = rows.length ? innerW / rows.length : 0;
  const center = (index: number) => MARGIN.left + band * (index + 0.5);

  const y = (value: number) => MARGIN.top + innerH - ((value - low) / (high - low)) * innerH;
  const labelEvery = Math.max(1, Math.ceil(rows.length / 6));

  const marks: React.ReactNode[] = [];
  if (width > 0 && hasData) {
    rows.forEach((row, index) => {
      const cx = center(index);
      if (mode === "grouped") {
        const barW = Math.min(24, Math.max(2, (band - 4 - 2 * (series.length - 1)) / series.length));
        const total = barW * series.length + 2 * (series.length - 1);
        series.forEach((s, k) => {
          const value = row.values[s.key] ?? 0;
          if (value <= 0) return;
          const top = y(value);
          marks.push(<path key={`${index}-${s.key}`} d={column(cx - total / 2 + k * (barW + 2), top, barW, y(0) - top, true)} fill={s.color} />);
        });
      } else if (mode === "stacked") {
        const barW = Math.min(24, Math.max(2, band - 4));
        const present = series.filter((s) => (row.values[s.key] ?? 0) > 0);
        let base = 0;
        present.forEach((s, k) => {
          const value = row.values[s.key] ?? 0;
          const bottom = y(base);
          const top = y(base + value);
          const last = k === present.length - 1;
          // 2px na cor da superfície separam os segmentos, sem contorno.
          const gap = last || bottom - top <= 3 ? 0 : 2;
          marks.push(<path key={`${index}-${s.key}`} d={column(cx - barW / 2, top + gap, barW, bottom - top - gap, last)} fill={s.color} />);
          base += value;
        });
      }
    });
    if (mode === "line") {
      series.forEach((s) => {
        const points = rows.map((row, index) => ({ index, value: row.values[s.key] }));
        let path = "";
        points.forEach(({ index, value }, position) => {
          if (value === null) return;
          const previous = position > 0 ? points[position - 1].value : null;
          path += `${previous === null ? "M" : "L"}${center(index)},${y(value)}`;
        });
        marks.push(<path key={`line-${s.key}`} d={path} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />);
        const dense = points.filter((p) => p.value !== null).length > 14;
        points.forEach(({ index, value }, position) => {
          if (value === null) return;
          const alone = (points[position - 1]?.value ?? null) === null && (points[position + 1]?.value ?? null) === null;
          if (dense && !alone && index !== rows.length - 1) return;
          marks.push(<circle key={`dot-${s.key}-${index}`} cx={center(index)} cy={y(value)} r={4} fill={s.color} stroke="var(--surface)" strokeWidth={2} />);
        });
      });
    }
  }

  const hovered = hover !== null ? rows[hover] : null;
  const flip = hover !== null && center(hover) > width / 2;

  return (
    <div ref={ref} className="relative min-w-0">
      {!hasData ? (
        <p className="flex items-center justify-center text-sm text-muted" style={{ height: HEIGHT }}>
          Sem dados neste período.
        </p>
      ) : (
        <svg width={width} height={HEIGHT} className="block max-w-full" role="img" aria-label={`${title}. Os valores estão na tabela logo abaixo.`} onMouseLeave={() => setHover(null)}>
          {ticks.map((value) => (
            <g key={value}>
              <line x1={MARGIN.left} x2={width - MARGIN.right} y1={y(value)} y2={y(value)} stroke="var(--line)" strokeWidth={1} />
              <text x={MARGIN.left - 6} y={y(value)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--muted)" className="tnum">
                {tick(value)}
              </text>
            </g>
          ))}
          {rows.map((row, index) =>
            (rows.length - 1 - index) % labelEvery === 0 ? (
              <text key={row.day} x={center(index)} y={HEIGHT - 6} textAnchor="middle" fontSize={11} fill="var(--muted)" className="tnum">
                {shortDay(row.day)}
              </text>
            ) : null,
          )}
          {hover !== null ? (
            mode === "line" ? (
              <line x1={center(hover)} x2={center(hover)} y1={MARGIN.top} y2={MARGIN.top + innerH} stroke="var(--line-strong)" strokeWidth={1} />
            ) : (
              <rect x={center(hover) - band / 2} y={MARGIN.top} width={band} height={innerH} fill="var(--line)" opacity={0.45} />
            )
          ) : null}
          {marks}
          {rows.map((row, index) => (
            <rect
              key={row.day}
              x={center(index) - band / 2}
              y={0}
              width={band}
              height={HEIGHT}
              fill="transparent"
              onMouseEnter={() => setHover(index)}
              onTouchStart={() => setHover(index)}
            />
          ))}
        </svg>
      )}
      {hovered && hover !== null ? (
        <div
          role="status"
          className="pointer-events-none absolute top-1 z-10 min-w-32 rounded-lg border border-line-strong bg-surface px-3 py-2 text-xs shadow-sm"
          style={flip ? { right: width - center(hover) + 10 } : { left: center(hover) + 10 }}
        >
          <p className="mb-1 text-muted">{shortDay(hovered.day)}</p>
          {series.map((s) => (
            <p key={s.key} className="flex items-center gap-2 whitespace-nowrap">
              <span aria-hidden className="h-0.5 w-3 rounded-full" style={{ background: s.color }} />
              <span className="tnum font-semibold">{hovered.values[s.key] === null ? "sem dado" : format(hovered.values[s.key] as number)}</span>
              <span className="text-muted">{s.label}</span>
            </p>
          ))}
        </div>
      ) : null}
      {hasData ? (
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer text-muted">Ver tabela</summary>
          <div className="mt-2 max-h-56 overflow-auto">
            <table className="w-full text-left">
              <thead className="text-muted">
                <tr>
                  <th className="py-1 pr-3 font-medium">Dia</th>
                  {series.map((s) => (
                    <th key={s.key} className="py-1 pr-3 text-right font-medium">
                      {s.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows
                  .filter((row) => series.some((s) => row.values[s.key] !== null && (mode === "line" || (row.values[s.key] as number) > 0)))
                  .map((row) => (
                    <tr key={row.day} className="border-t border-line">
                      <td className="tnum py-1 pr-3">{shortDay(row.day)}</td>
                      {series.map((s) => (
                        <td key={s.key} className="tnum py-1 pr-3 text-right">
                          {row.values[s.key] === null ? "—" : format(row.values[s.key] as number)}
                        </td>
                      ))}
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </div>
  );
}
