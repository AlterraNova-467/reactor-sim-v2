import React from "react";
import type { HeatRejectionId, HxStageId, PowerCycleId } from "./cycleCatalog";
import { processLoopLabels } from "./cycleCatalog";
import {
  computePreviewLayout,
  previewKind,
  type PreviewLabel,
  type PreviewLoop,
  type PreviewSymbol,
} from "./previewLayout";

const FLOW = {
  hot: "var(--rs-flow-hot)",
  warm: "var(--rs-flow-warm)",
  cooled: "var(--rs-flow-cooled)",
  cold: "var(--rs-flow-cold)",
  steam: "var(--rs-flow-steam)",
  exhaust: "var(--rs-flow-exhaust)",
  condensate: "var(--rs-flow-condensate)",
} as const;

const SHELL = "#1C2530";
const FILL = "#EEF2F6";
const INNER = "#34485B";
const LOOP = "#6B7888";

interface PlantPreviewProps {
  cycle: PowerCycleId;
  hx: HxStageId;
  heatRejection: HeatRejectionId;
}

function Grid(): React.ReactElement {
  const lines: React.ReactElement[] = [];
  for (let x = 0; x <= 826; x += 20) {
    lines.push(
      <line
        key={"v" + x}
        x1={x}
        y1={0}
        x2={x}
        y2={500}
        stroke={x % 100 === 0 ? "#E8EDF2" : "#F0F3F6"}
        strokeWidth={0.5}
      />
    );
  }
  for (let y = 0; y <= 500; y += 20) {
    lines.push(
      <line
        key={"h" + y}
        x1={0}
        y1={y}
        x2={826}
        y2={y}
        stroke={y % 100 === 0 ? "#E8EDF2" : "#F0F3F6"}
        strokeWidth={0.5}
      />
    );
  }
  return <g data-testid="preview-grid">{lines}</g>;
}

function LoopBoundary({ loop }: { loop: PreviewLoop }): React.ReactElement {
  const label = loop.labelBox;
  return (
    <g data-loop-boundary={loop.id} data-testid={"loop-" + loop.id}>
      {loop.path ? (
        <path
          d={loop.path}
          fill="none"
          stroke={LOOP}
          strokeWidth={1.4}
          strokeDasharray="1.4 3.6"
          strokeLinecap="round"
        />
      ) : (
        <rect
          x={loop.x}
          y={loop.y}
          width={loop.w}
          height={loop.h}
          fill="none"
          stroke={LOOP}
          strokeWidth={1.4}
          strokeDasharray="1.4 3.6"
          strokeLinecap="round"
        />
      )}
      <rect
        x={label.x - 4}
        y={label.y}
        width={Math.max(72, label.w + 8)}
        height={12}
        fill="#FBFCFD"
      />
      <PreviewText label={label} />
    </g>
  );
}

function PreviewText({ label }: { label: PreviewLabel }): React.ReactElement {
  return (
    <text
      x={label.textX}
      y={label.baseline}
      textAnchor={label.anchor}
      fill={label.fill}
      fontFamily={label.mono ? "IBM Plex Mono, monospace" : "Source Sans 3, sans-serif"}
      fontSize={10}
      fontWeight={label.weight}
      letterSpacing={label.mono ? "0.6" : undefined}
      data-preview-label={label.id}
    >
      {label.text}
    </text>
  );
}

function Reactor({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y } = symbol;
  return (
    <g data-symbol="reactor">
      <path
        d={`M${x} ${y + 26} C${x} ${y + 10} ${x + 18} ${y} ${x + 48} ${y} C${x + 78} ${y} ${x + 96} ${y + 10} ${x + 96} ${y + 26} V${y + 214} C${x + 96} ${y + 230} ${x + 78} ${y + 240} ${x + 48} ${y + 240} C${x + 18} ${y + 240} ${x} ${y + 230} ${x} ${y + 214} Z`}
        fill={FILL}
        stroke={SHELL}
        strokeWidth={1.4}
      />
      <path d={`M${x} ${y + 26} H${x + 96} M${x} ${y + 214} H${x + 96}`} stroke={INNER} />
      <path d={`M${x + 15} ${y + 36} V${y + 204} M${x + 81} ${y + 36} V${y + 204}`} stroke="#6B7C8D" />
      <rect x={x + 24} y={y + 48} width={6} height={144} fill="none" stroke={INNER} />
      <rect x={x + 38} y={y + 48} width={6} height={144} fill="none" stroke={INNER} />
      <rect x={x + 52} y={y + 48} width={6} height={144} fill="none" stroke={INNER} />
      <rect x={x + 66} y={y + 48} width={6} height={144} fill="none" stroke={INNER} />
      <rect x={x - 4} y={y + 70} width={8} height={10} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <rect x={x - 4} y={y + 160} width={8} height={10} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <rect x={x + 92} y={y + 70} width={8} height={10} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <rect x={x + 92} y={y + 160} width={8} height={10} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
    </g>
  );
}

function HxBlock({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y, w, h } = symbol;
  const coil = (side: "left" | "right", colors: [string, string, string]) => {
    const origin = side === "left" ? x + 8 : x + w - 8;
    const dir = side === "left" ? 1 : -1;
    const reach = Math.max(16, w * 0.26);
    const segs = [
      { y0: y + 10, y1: y + h * 0.38, color: colors[0] },
      { y0: y + h * 0.38, y1: y + h * 0.62, color: colors[1] },
      { y0: y + h * 0.62, y1: y + h - 10, color: colors[2] },
    ];
    return segs.map((seg, index) => {
      const pts: string[] = [];
      let yy = seg.y0;
      let flip = index % 2 === 0;
      pts.push(`${origin} ${yy}`);
      while (yy < seg.y1 - 8) {
        yy += 14;
        pts.push(`${origin + dir * (flip ? reach : 8)} ${yy}`);
        flip = !flip;
      }
      pts.push(`${origin} ${Math.min(yy + 8, seg.y1)}`);
      return (
        <polyline
          key={side + index}
          points={pts.join(" ")}
          fill="none"
          stroke={seg.color}
          strokeWidth={1.4}
        />
      );
    });
  };

  return (
    <g data-symbol={symbol.kind} data-hx-label={symbol.label}>
      <rect x={x} y={y} width={w} height={h} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      {coil("left", ["#B54538", "#BE6036", "#C67A34"])}
      {coil("right", ["#C45E33", "#846964", "#3A6F96"])}
    </g>
  );
}

function Turbine({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y, w, h } = symbol;
  return (
    <g data-symbol="turbine" data-turbine-label={symbol.label}>
      <path
        d={`M${x} ${y + h * 0.25} L${x + w} ${y} V${y + h} L${x} ${y + h * 0.75} Z`}
        fill={FILL}
        stroke={SHELL}
        strokeWidth={1.4}
      />
    </g>
  );
}

function Generator({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y, w } = symbol;
  const r = w / 2;
  return (
    <g data-symbol="generator">
      <circle cx={x + r} cy={y + r} r={r} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
    </g>
  );
}

function Condenser({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y } = symbol;
  return (
    <g data-symbol="condenser">
      <path
        d={`M${x + 20} ${y} H${x + 252} C${x + 268} ${y} ${x + 272} ${y + 14} ${x + 272} ${y + 32} C${x + 272} ${y + 50} ${x + 268} ${y + 64} ${x + 252} ${y + 64} H${x + 20} C${x + 4} ${y + 64} ${x} ${y + 50} ${x} ${y + 32} C${x} ${y + 14} ${x + 4} ${y} ${x + 20} ${y} Z`}
        fill={FILL}
        stroke={SHELL}
        strokeWidth={1.4}
      />
      <path
        d={`M${x + 28} ${y} V${y + 64} M${x + 244} ${y} V${y + 64} M${x + 28} ${y + 20} H${x + 244} M${x + 28} ${y + 32} H${x + 244} M${x + 28} ${y + 44} H${x + 244}`}
        stroke={INNER}
      />
    </g>
  );
}

function Pump({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y } = symbol;
  return (
    <g data-symbol="pump" data-pump-label={symbol.label}>
      <circle cx={x + 16} cy={y + 16} r={16} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      {symbol.direction === "up" ? (
        <path
          d={`M${x + 16} ${y + 10} L${x + 9} ${y + 22} H${x + 23} Z`}
          fill="none"
          stroke={INNER}
          strokeWidth={1.1}
        />
      ) : (
        <path
          d={`M${x + 10} ${y + 16} L${x + 22} ${y + 9} V${y + 23} Z`}
          fill="none"
          stroke={INNER}
          strokeWidth={1.1}
        />
      )}
    </g>
  );
}

function HeatSink({ symbol }: { symbol: PreviewSymbol }): React.ReactElement {
  const { x, y, heat } = symbol;
  if (heat === "cooling_tower") {
    return (
      <g data-symbol="heat-sink" data-heat-rejection="cooling_tower">
        <path
          d={`M${x + 16} ${y} C${x + 18} ${y + 18} ${x + 20} ${y + 36} ${x + 8} ${y + 80} H${x + 80} C${x + 68} ${y + 36} ${x + 70} ${y + 18} ${x + 72} ${y} Z`}
          fill={FILL}
          stroke={SHELL}
          strokeWidth={1.4}
        />
        <path d={`M${x + 12} ${y + 80} H${x + 76}`} stroke={INNER} />
      </g>
    );
  }
  if (heat === "once_through") {
    return (
      <g data-symbol="heat-sink" data-heat-rejection="once_through">
        <path
          d={`M${x} ${y + 28} H${x + 88} M${x + 72} ${y + 20} L${x + 88} ${y + 28} L${x + 72} ${y + 36}`}
          fill="none"
          stroke={SHELL}
          strokeWidth={1.4}
        />
        <path d={`M${x} ${y + 48} H${x + 88} M${x} ${y + 68} H${x + 88}`} stroke={SHELL} strokeWidth={1.4} />
      </g>
    );
  }
  return (
    <g data-symbol="heat-sink" data-heat-rejection="dry_air">
      <rect x={x + 8} y={y + 8} width={72} height={64} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <circle cx={x + 44} cy={y + 40} r={18} fill="none" stroke={INNER} strokeWidth={1} />
      <path d={`M${x + 44} ${y + 22} V${y + 58} M${x + 26} ${y + 40} H${x + 62}`} stroke={INNER} />
    </g>
  );
}

function renderSymbol(symbol: PreviewSymbol): React.ReactElement {
  if (symbol.kind === "reactor") return <Reactor key={symbol.id} symbol={symbol} />;
  if (symbol.kind === "hx" || symbol.kind === "hrsg") return <HxBlock key={symbol.id} symbol={symbol} />;
  if (symbol.kind === "turbine") return <Turbine key={symbol.id} symbol={symbol} />;
  if (symbol.kind === "generator") return <Generator key={symbol.id} symbol={symbol} />;
  if (symbol.kind === "condenser") return <Condenser key={symbol.id} symbol={symbol} />;
  if (symbol.kind === "pump") return <Pump key={symbol.id} symbol={symbol} />;
  return <HeatSink key={symbol.id} symbol={symbol} />;
}

function Arrow({
  x,
  y,
  dir,
  color,
}: {
  x: number;
  y: number;
  dir: "right" | "left" | "down" | "up";
  color: string;
}): React.ReactElement {
  const points =
    dir === "right"
      ? `${x},${y - 3} ${x + 6},${y} ${x},${y + 3}`
      : dir === "left"
        ? `${x},${y - 3} ${x - 6},${y} ${x},${y + 3}`
        : dir === "down"
          ? `${x - 3},${y} ${x},${y + 6} ${x + 3},${y}`
          : `${x - 3},${y} ${x},${y - 6} ${x + 3},${y}`;
  return <polygon points={points} fill={color} />;
}

function Legend(): React.ReactElement {
  const items = [
    { label: "Hot", color: FLOW.hot },
    { label: "Warm", color: FLOW.warm },
    { label: "Cooled", color: FLOW.cooled },
    { label: "Cold", color: FLOW.cold },
  ];
  return (
    <g data-testid="preview-legend">
      <rect x={24} y={457} width={272} height={26} fill="#FBFCFD" stroke="#CBD3DC" />
      {items.map((item, index) => {
        const x = 34 + index * 64;
        return (
          <g key={item.label}>
            <rect x={x} y={469} width={18} height={2} fill={item.color} />
            <text
              x={x + 24}
              y={473}
              fill={SHELL}
              fontFamily="Source Sans 3, sans-serif"
              fontSize={10}
              fontWeight={500}
            >
              {item.label}
            </text>
          </g>
        );
      })}
    </g>
  );
}

export const PlantPreview: React.FC<PlantPreviewProps> = ({
  cycle,
  hx,
  heatRejection,
}) => {
  const layout = computePreviewLayout(cycle, hx, heatRejection);
  const kind = previewKind(cycle, hx, heatRejection);
  const loopCount = processLoopLabels(hx).length + 1;

  return (
    <svg
      className="rs-cycle-preview-svg"
      viewBox="0 0 826 500"
      role="img"
      aria-label="Generalized plant loop preview"
      data-testid="plant-preview"
      data-preview-kind={kind}
      data-loop-count={String(loopCount)}
      data-cycle={cycle}
      data-hx={String(hx)}
      data-heat-rejection={heatRejection}
    >
      <rect width="826" height="500" fill="#FBFCFD" />
      <Grid />
      {/* Other combinations stay preliminary until the UX Designer draws them (OQ-1). */}
      <g data-preview-layout={layout.kind}>
        {layout.loops.map((loop) => (
          <LoopBoundary key={loop.id} loop={loop} />
        ))}
        {layout.symbols.map((symbol) => renderSymbol(symbol))}
        {layout.shaft ? (
          <line
            x1={layout.shaft.x1}
            y1={layout.shaft.y1}
            x2={layout.shaft.x2}
            y2={layout.shaft.y2}
            stroke={SHELL}
            strokeWidth={1}
            strokeDasharray="4 3"
          />
        ) : null}
        {layout.pipes.map((pipe, index) => (
          <path
            key={"pipe-" + String(index)}
            d={pipe.d}
            fill="none"
            stroke={pipe.color}
            strokeWidth={1.5}
            data-testid={pipe.id ? "pipe-" + pipe.id : undefined}
          />
        ))}
        {layout.arrows.map((arrow, index) => (
          <Arrow key={"arrow-" + String(index)} {...arrow} />
        ))}
        {layout.labels
          .filter((label) => !label.id.startsWith("loop-") && !label.id.startsWith("legend-"))
          .map((label) => (
            <PreviewText key={label.id} label={label} />
          ))}
      </g>
      <Legend />
    </svg>
  );
};
