import React from "react";
import {
  isReferencePreview,
  processLoopLabels,
  type HeatRejectionId,
  type HxStageId,
  type PowerCycleId,
} from "./cycleCatalog";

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

function LoopBox({
  id,
  label,
  x,
  y,
  w,
  h,
}: {
  id: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
}): React.ReactElement {
  return (
    <g data-loop-boundary={id} data-testid={"loop-" + id}>
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        fill="none"
        stroke={LOOP}
        strokeWidth={1.4}
        strokeDasharray="1.4 3.6"
        strokeLinecap="round"
      />
      <rect x={x + 8} y={y - 6} width={Math.max(72, label.length * 6.2)} height={12} fill="#FBFCFD" />
      <text
        x={x + 12}
        y={y + 4}
        fill="#4E5C6C"
        fontFamily="IBM Plex Mono, monospace"
        fontSize={10}
        fontWeight={600}
        letterSpacing="0.6"
      >
        {label}
      </text>
    </g>
  );
}

function Reactor({ x, y }: { x: number; y: number }): React.ReactElement {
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
      <text
        x={x + 48}
        y={y + 258}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        Reactor
      </text>
    </g>
  );
}

function HxBlock({
  x,
  y,
  label,
  width = 108,
  height = 180,
}: {
  x: number;
  y: number;
  label: string;
  width?: number;
  height?: number;
}): React.ReactElement {
  const coil = (side: "left" | "right", colors: [string, string, string]) => {
    const origin = side === "left" ? x + 8 : x + width - 8;
    const dir = side === "left" ? 1 : -1;
    const reach = Math.max(18, width * 0.26);
    const segs = [
      { y0: y + 12, y1: y + height * 0.38, color: colors[0] },
      { y0: y + height * 0.38, y1: y + height * 0.62, color: colors[1] },
      { y0: y + height * 0.62, y1: y + height - 12, color: colors[2] },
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
    <g data-symbol="hx" data-hx-label={label}>
      <rect x={x} y={y} width={width} height={height} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      {coil("left", ["#B54538", "#BE6036", "#C67A34"])}
      {coil("right", ["#C45E33", "#846964", "#3A6F96"])}
      <text
        x={x + width / 2}
        y={y + height + 18}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        {label}
      </text>
    </g>
  );
}

function Turbine({
  x,
  y,
  label,
}: {
  x: number;
  y: number;
  label: string;
}): React.ReactElement {
  return (
    <g data-symbol="turbine">
      <path
        d={`M${x} ${y + 24} L${x + 96} ${y} V${y + 96} L${x} ${y + 72} Z`}
        fill={FILL}
        stroke={SHELL}
        strokeWidth={1.4}
      />
      <text
        x={x + 48}
        y={y - 8}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        {label}
      </text>
    </g>
  );
}

function Generator({ x, y }: { x: number; y: number }): React.ReactElement {
  return (
    <g data-symbol="generator">
      <circle cx={x + 28} cy={y + 28} r={28} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <text
        x={x + 28}
        y={y + 32}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={500}
      >
        G
      </text>
      <text
        x={x + 28}
        y={y - 8}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        Generator
      </text>
    </g>
  );
}

function Condenser({ x, y }: { x: number; y: number }): React.ReactElement {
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
      <text
        x={x + 136}
        y={y - 8}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        Condenser
      </text>
    </g>
  );
}

function Pump({
  x,
  y,
  label,
  direction,
}: {
  x: number;
  y: number;
  label: string;
  direction: "left" | "up";
}): React.ReactElement {
  return (
    <g data-symbol="pump" data-pump-label={label}>
      <circle cx={x + 16} cy={y + 16} r={16} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      {direction === "left" ? (
        <path
          d={`M${x + 10} ${y + 16} L${x + 22} ${y + 9} V${y + 23} Z`}
          fill="none"
          stroke={INNER}
          strokeWidth={1.1}
        />
      ) : (
        <path
          d={`M${x + 16} ${y + 10} L${x + 9} ${y + 22} H${x + 23} Z`}
          fill="none"
          stroke={INNER}
          strokeWidth={1.1}
        />
      )}
      <text
        x={x + 16}
        y={y + 46}
        textAnchor="middle"
        fill="#46515E"
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={500}
      >
        {label}
      </text>
    </g>
  );
}

function HeatSink({
  x,
  y,
  heat,
}: {
  x: number;
  y: number;
  heat: HeatRejectionId;
}): React.ReactElement {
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
        <text
          x={x + 44}
          y={y + 96}
          textAnchor="middle"
          fill={SHELL}
          fontFamily="Source Sans 3, sans-serif"
          fontSize={10}
          fontWeight={600}
        >
          Heat Sink
        </text>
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
        <text
          x={x + 44}
          y={y + 88}
          textAnchor="middle"
          fill={SHELL}
          fontFamily="Source Sans 3, sans-serif"
          fontSize={10}
          fontWeight={600}
        >
          Heat Sink
        </text>
      </g>
    );
  }
  return (
    <g data-symbol="heat-sink" data-heat-rejection="dry_air">
      <rect x={x + 8} y={y + 8} width={72} height={64} fill={FILL} stroke={SHELL} strokeWidth={1.4} />
      <circle cx={x + 44} cy={y + 40} r={18} fill="none" stroke={INNER} strokeWidth={1} />
      <path d={`M${x + 44} ${y + 22} V${y + 58} M${x + 26} ${y + 40} H${x + 62}`} stroke={INNER} />
      <text
        x={x + 44}
        y={y + 88}
        textAnchor="middle"
        fill={SHELL}
        fontFamily="Source Sans 3, sans-serif"
        fontSize={10}
        fontWeight={600}
      >
        Heat Sink
      </text>
    </g>
  );
}

function Pipe({
  d,
  color,
}: {
  d: string;
  color: string;
}): React.ReactElement {
  return <path d={d} fill="none" stroke={color} strokeWidth={1.5} />;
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

function ReferenceRankinePreview({
  heatRejection,
}: {
  heatRejection: HeatRejectionId;
}): React.ReactElement {
  return (
    <g data-preview-layout="reference">
      <LoopBox id="primary" label="PRIMARY LOOP" x={18} y={27} w={266} h={334} />
      <g data-loop-boundary="power" data-testid="loop-power">
        <path
          d="M289 27 H802 V277 H466 V361 H289 Z"
          fill="none"
          stroke={LOOP}
          strokeWidth={1.4}
          strokeDasharray="1.4 3.6"
          strokeLinecap="round"
        />
        <rect x={298} y={21} width={78} height={12} fill="#FBFCFD" />
        <text
          x={306}
          y={32}
          fill="#4E5C6C"
          fontFamily="IBM Plex Mono, monospace"
          fontSize={10}
          fontWeight={600}
          letterSpacing="0.6"
        >
          POWER LOOP
        </text>
      </g>
      <LoopBox id="cooling" label="COOLING LOOP" x={474} y={277} w={320} h={198} />
      <Reactor x={35} y={76} />
      <HxBlock x={229} y={106} label="HX1" />
      <Turbine x={575} y={68} label="Turbine" />
      <line
        x1={671}
        y1={116}
        x2={727}
        y2={116}
        stroke={SHELL}
        strokeWidth={1}
        strokeDasharray="4 3"
      />
      <Generator x={727} y={88} />
      <Condenser x={487} y={244} />
      <Pump x={161} y={260} label="Primary Pump" direction="left" />
      <Pump x={399} y={260} label="Feed Pump" direction="left" />
      <Pump x={495} y={338} label="Cooling Pump" direction="up" />
      <HeatSink x={579} y={348} heat={heatRejection} />

      <Pipe d="M131 116 H229" color={FLOW.hot} />
      <Arrow x={221} y={116} dir="right" color={FLOW.hot} />
      <Pipe d="M229 276 H193" color={FLOW.warm} />
      <Pipe d="M161 276 H131 V216" color={FLOW.warm} />
      <Arrow x={131} y={208} dir="up" color={FLOW.warm} />

      <Pipe d="M337 116 H575" color={FLOW.steam} />
      <Arrow x={567} y={116} dir="right" color={FLOW.steam} />
      <Pipe d="M623 164 V244" color={FLOW.exhaust} />
      <Arrow x={623} y={236} dir="down" color={FLOW.exhaust} />
      <Pipe d="M487 276 H431" color={FLOW.condensate} />
      <Pipe d="M399 276 H337 V226" color={FLOW.condensate} />
      <Arrow x={337} y={218} dir="up" color={FLOW.condensate} />

      <Pipe d="M759 276 H792 V388 H667" color={FLOW.cooled} />
      <Arrow x={680} y={388} dir="left" color={FLOW.cooled} />
      <Pipe d="M595 388 H527" color={FLOW.cold} />
      <Pipe d="M511 338 V300" color={FLOW.cold} />
      <Arrow x={511} y={322} dir="up" color={FLOW.cold} />
    </g>
  );
}

/**
 * Preliminary layouts for combinations the UX Designer has not drawn (OQ-1).
 * Built from the same DS2 symbol set. Loop boundaries follow the HX stage
 * count. These drawings must not contradict the current selection.
 */
function PreliminaryPreview({
  cycle,
  hx,
  heatRejection,
}: PlantPreviewProps): React.ReactElement {
  const labels = processLoopLabels(hx);
  const hxCount = hx === 3 ? 3 : hx;
  const showCondenser = cycle !== "brayton";
  const showCompressor = cycle !== "rankine";
  const hxWidth = hxCount >= 3 ? 70 : 86;
  const hxGap = 14;
  const hxStart = 148;
  const lastHxRight =
    hxCount === 0 ? 131 : hxStart + hxCount * hxWidth + (hxCount - 1) * hxGap;
  const turbineX = Math.min(575, Math.max(470, lastHxRight + 28));
  const condenserX =
    cycle === "combined"
      ? 500
      : Math.max(lastHxRight + 18, Math.min(487, turbineX - 36));
  const condenserY = cycle === "combined" ? 262 : 214;
  const processRight = 802;
  const loopW = (processRight - 16) / labels.length;
  const hotY = 116;
  const returnY = cycle === "combined" ? 268 : 250;
  const hxTop = 96;
  const hxHeight = 140;
  const hxReturnY = hxTop + hxHeight - 10;
  const feedPumpX =
    cycle === "combined" ? 448 : Math.max(lastHxRight + 8, condenserX - 56);

  return (
    <g data-preview-layout="preliminary">
      {labels.map((label, index) => (
        <LoopBox
          key={label}
          id={"process-" + String(index)}
          label={label}
          x={16 + index * loopW}
          y={22}
          w={loopW - 4}
          h={300}
        />
      ))}
      <LoopBox id="cooling" label="COOLING LOOP" x={430} y={328} w={372} h={128} />

      <Reactor x={28} y={62} />

      {Array.from({ length: hxCount }, (_, index) => {
        const x = hxStart + index * (hxWidth + hxGap);
        return (
          <React.Fragment key={"hx" + index}>
            {index > 0 ? (
              <Pipe
                d={`M${x - hxGap} ${hotY} H${x}`}
                color={FLOW.steam}
              />
            ) : null}
            <HxBlock
              x={x}
              y={hxTop}
              width={hxWidth}
              height={hxHeight}
              label={"HX" + String(index + 1)}
            />
          </React.Fragment>
        );
      })}

      {hxCount > 0 ? (
        <>
          <Pipe d={`M124 ${hotY} H${hxStart}`} color={FLOW.hot} />
          <Arrow x={hxStart - 8} y={hotY} dir="right" color={FLOW.hot} />
          <Pipe d={`M${hxStart} ${hxReturnY} H156 V${returnY} H124`} color={FLOW.warm} />
          <Pump x={148} y={returnY - 16} label="Primary Pump" direction="left" />
        </>
      ) : (
        <>
          <Pipe d={`M180 ${returnY} H124 V216`} color={FLOW.warm} />
          <Pump
            x={148}
            y={returnY - 16}
            label="Circulating Pump"
            direction="left"
          />
        </>
      )}

      {showCompressor ? (
        <Pump
          x={Math.max(250, lastHxRight + 12)}
          y={returnY - 16}
          label="Compressor"
          direction="left"
        />
      ) : null}

      <Turbine x={turbineX} y={48} label="Turbine" />
      {cycle === "combined" ? (
        <Turbine x={turbineX} y={128} label="Turbine" />
      ) : null}
      <line
        x1={turbineX + 96}
        y1={96}
        x2={Math.min(760, turbineX + 140)}
        y2={96}
        stroke={SHELL}
        strokeWidth={1}
        strokeDasharray="4 3"
      />
      <Generator x={Math.min(732, turbineX + 140)} y={68} />

      {hxCount > 0 ? (
        <Pipe d={`M${lastHxRight} ${hotY} H${turbineX}`} color={FLOW.steam} />
      ) : (
        <Pipe d={`M124 ${hotY} H${turbineX}`} color={FLOW.hot} />
      )}
      <Arrow x={turbineX - 8} y={hotY} dir="right" color={hxCount > 0 ? FLOW.steam : FLOW.hot} />

      {showCondenser ? (
        <>
          <Condenser x={condenserX} y={condenserY} />
          <Pump
            x={feedPumpX}
            y={returnY - 16}
            label="Feed Pump"
            direction="left"
          />
          <Pipe d={`M${turbineX + 48} 144 V${condenserY}`} color={FLOW.exhaust} />
          {cycle === "combined" ? (
            <Pipe d={`M${turbineX + 48} 224 V${condenserY}`} color={FLOW.exhaust} />
          ) : null}
          <Pipe
            d={`M${condenserX} ${condenserY + 32} H${feedPumpX + 32} V${returnY}`}
            color={FLOW.condensate}
          />
          {hxCount > 0 ? (
            <Pipe
              d={`M${feedPumpX} ${returnY} H${lastHxRight} V${hxReturnY}`}
              color={FLOW.condensate}
            />
          ) : (
            <Pipe
              d={`M${feedPumpX} ${returnY} H124 V216`}
              color={FLOW.condensate}
            />
          )}
        </>
      ) : (
        <>
          <Pipe
            d={`M${turbineX + 48} 144 V${returnY} H${Math.max(250, lastHxRight + 12) + 32}`}
            color={FLOW.exhaust}
          />
          <Pipe
            d={`M${Math.max(250, lastHxRight + 12)} ${returnY} H180 V216 H124`}
            color={FLOW.warm}
          />
        </>
      )}

      <Pump x={495} y={338} label="Cooling Pump" direction="up" />
      <HeatSink x={579} y={348} heat={heatRejection} />
      <Pipe
        d={
          showCondenser
            ? `M${condenserX + 272} ${condenserY + 32} H792 V388 H667`
            : "M623 372 H667"
        }
        color={FLOW.cooled}
      />
      <Pipe d="M595 388 H527" color={FLOW.cold} />
      <Pipe d="M511 338 V308" color={FLOW.cold} />
      <Pipe
        d={
          showCondenser
            ? `M511 308 V${condenserY + 64} H${condenserX + 40}`
            : "M511 308 V372 H595"
        }
        color={FLOW.cold}
      />
    </g>
  );
}

export const PlantPreview: React.FC<PlantPreviewProps> = ({
  cycle,
  hx,
  heatRejection,
}) => {
  // Rankine + 1 HX reuses the drawn arrangement. Heat sinks other than
  // Cooling Tower stay preliminary (OQ-1) and only swap the heat-rejection symbol.
  const rankineIndirect = cycle === "rankine" && hx === 1;
  const reference = isReferencePreview(cycle, hx, heatRejection);
  const loopCount = processLoopLabels(hx).length + 1;

  return (
    <svg
      className="rs-cycle-preview-svg"
      viewBox="0 0 826 500"
      role="img"
      aria-label="Generalized plant loop preview"
      data-testid="plant-preview"
      data-preview-kind={reference ? "reference" : "preliminary"}
      data-loop-count={String(loopCount)}
      data-cycle={cycle}
      data-hx={String(hx)}
      data-heat-rejection={heatRejection}
    >
      <rect width="826" height="500" fill="#FBFCFD" />
      <Grid />
      {rankineIndirect ? (
        <ReferenceRankinePreview heatRejection={heatRejection} />
      ) : (
        <PreliminaryPreview cycle={cycle} hx={hx} heatRejection={heatRejection} />
      )}
      <Legend />
    </svg>
  );
};
