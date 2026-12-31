import React from "react";
import type { ArchetypeId } from "./archetypeCatalog";

const STROKE = "#3d4a58";
const STROKE_SOFT = "#6a7684";
const FILL = "#f8fafc";
const HATCH = "#8b97a4";
const GRID = "#e4e9ef";

function DraftingFrame({
  children,
}: {
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <svg
      className="rs-archetype-cross-section"
      viewBox="0 0 412 219"
      width="100%"
      height="100%"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="0" y="0" width="412" height="219" fill={FILL} />
      <g stroke={GRID} strokeWidth="0.6">
        {Array.from({ length: 21 }, (_, i) => (
          <line key={"v" + i} x1={i * 20} y1="0" x2={i * 20} y2="219" />
        ))}
        {Array.from({ length: 12 }, (_, i) => (
          <line key={"h" + i} x1="0" y1={i * 20} x2="412" y2={i * 20} />
        ))}
      </g>
      <g stroke={STROKE_SOFT} strokeWidth="1" fill="none">
        <path d="M10 18 V10 H18" />
        <path d="M394 10 H402 V18" />
        <path d="M10 201 V209 H18" />
        <path d="M394 209 H402 V201" />
      </g>
      <g stroke={STROKE_SOFT} strokeWidth="0.7" strokeDasharray="7 4">
        <line x1="206" y1="8" x2="206" y2="211" />
        <line x1="18" y1="109.5" x2="394" y2="109.5" />
      </g>
      {children}
    </svg>
  );
}

function HatchPattern({ id }: { id: string }): React.ReactElement {
  return (
    <pattern
      id={id}
      patternUnits="userSpaceOnUse"
      width="5"
      height="5"
      patternTransform="rotate(38)"
    >
      <line x1="0" y1="0" x2="0" y2="5" stroke={HATCH} strokeWidth="0.7" />
    </pattern>
  );
}

function Pin({
  cx,
  cy,
  r,
  instrument,
}: {
  cx: number;
  cy: number;
  r: number;
  instrument?: boolean;
}): React.ReactElement {
  return (
    <g>
      <circle cx={cx} cy={cy} r={r} fill={FILL} stroke={STROKE} strokeWidth="1" />
      <circle
        cx={cx}
        cy={cy}
        r={r * 0.62}
        fill="none"
        stroke={STROKE}
        strokeWidth="0.8"
      />
      {instrument ? (
        <circle
          cx={cx}
          cy={cy}
          r={r * 0.28}
          fill="none"
          stroke={STROKE}
          strokeWidth="0.7"
        />
      ) : null}
    </g>
  );
}

function SquarePinLatticeArt(): React.ReactElement {
  const cols = 10;
  const rows = 10;
  const pitch = 16.2;
  const originX = 206 - ((cols - 1) * pitch) / 2;
  const originY = 109.5 - ((rows - 1) * pitch) / 2;
  const guide = new Set(["3,6", "6,3"]);
  const instrument = new Set([
    "0,0",
    "0,9",
    "9,0",
    "9,9",
    "0,4",
    "0,5",
    "9,4",
    "9,5",
    "4,0",
    "5,0",
    "4,9",
    "5,9",
    "3,5",
    "4,6",
    "5,3",
    "6,4",
    "2,2",
    "2,7",
    "7,2",
    "7,7",
  ]);
  const pins: React.ReactElement[] = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const key = row + "," + col;
      const cx = originX + col * pitch;
      const cy = originY + row * pitch;
      if (guide.has(key)) {
        pins.push(
          <circle
            key={key}
            cx={cx}
            cy={cy}
            r={11.4}
            fill={FILL}
            stroke={STROKE}
            strokeWidth="1.6"
          />
        );
        continue;
      }
      pins.push(
        <Pin
          key={key}
          cx={cx}
          cy={cy}
          r={5.3}
          instrument={instrument.has(key)}
        />
      );
    }
  }
  return (
    <DraftingFrame>
      <rect
        x="118"
        y="18"
        width="176"
        height="183"
        rx="10"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <rect
        x="124"
        y="24"
        width="164"
        height="171"
        rx="7"
        fill="none"
        stroke={STROKE}
        strokeWidth="1.1"
      />
      {pins}
    </DraftingFrame>
  );
}

function hexPoints(
  cx: number,
  cy: number,
  radius: number,
  pointy: boolean
): string {
  const points: string[] = [];
  for (let i = 0; i < 6; i += 1) {
    const angle = ((pointy ? -90 : 0) + i * 60) * (Math.PI / 180);
    points.push(cx + radius * Math.cos(angle) + "," + (cy + radius * Math.sin(angle)));
  }
  return points.join(" ");
}

function insidePointyHex(
  x: number,
  y: number,
  cx: number,
  cy: number,
  radius: number
): boolean {
  const dx = Math.abs(x - cx);
  const dy = Math.abs(y - cy);
  const halfWidth = (radius * Math.sqrt(3)) / 2;
  if (dx > halfWidth || dy > radius) {
    return false;
  }
  return dy <= radius - dx / Math.sqrt(3);
}

function HexagonalPinLatticeArt(): React.ReactElement {
  const clipId = "rs-arch-clip-hex-pin";
  const pins: React.ReactElement[] = [];
  const pitch = 12.2;
  const rowPitch = pitch * Math.sqrt(3) * 0.5;
  const rows = 13;
  const instrument = new Set([
    "0,0",
    "2,1",
    "2,-1",
    "4,2",
    "4,-2",
    "4,0",
    "6,3",
    "6,-3",
    "6,0",
    "8,2",
    "8,-2",
    "10,1",
    "10,-1",
    "12,0",
    "3,0",
    "9,0",
    "6,1",
    "6,-1",
  ]);
  for (let row = 0; row < rows; row += 1) {
    const q = row - 6;
    const cols = 13 - Math.abs(q);
    for (let col = 0; col < cols; col += 1) {
      const r = col - (cols - 1) / 2;
      const cx = 206 + r * pitch;
      const cy = 109.5 + q * rowPitch;
      if (!insidePointyHex(cx, cy, 206, 109.5, 78)) {
        continue;
      }
      pins.push(
        <Pin
          key={row + "-" + col}
          cx={cx}
          cy={cy}
          r={3.9}
          instrument={instrument.has(row + "," + Math.round(r))}
        />
      );
    }
  }
  return (
    <DraftingFrame>
      <defs>
        <clipPath id={clipId}>
          <polygon points={hexPoints(206, 109.5, 80, true)} />
        </clipPath>
      </defs>
      <polygon
        points={hexPoints(206, 109.5, 92, true)}
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <polygon
        points={hexPoints(206, 109.5, 86, true)}
        fill="none"
        stroke={STROKE}
        strokeWidth="1.1"
      />
      <g clipPath={"url(#" + clipId + ")"}>{pins}</g>
    </DraftingFrame>
  );
}

function packedChannelCircles(
  cx: number,
  cy: number,
  radius: number
): React.ReactElement[] {
  const circles: React.ReactElement[] = [];
  const pitch = 3.8;
  const rowPitch = pitch * Math.sqrt(3) * 0.5;
  let index = 0;
  for (let row = -4; row <= 4; row += 1) {
    for (let col = -4; col <= 4; col += 1) {
      const x = cx + col * pitch + (row % 2 === 0 ? 0 : pitch / 2);
      const y = cy + row * rowPitch;
      const dx = x - cx;
      const dy = y - cy;
      if (dx * dx + dy * dy <= (radius - 2.4) * (radius - 2.4)) {
        circles.push(
          <circle
            key={index}
            cx={x}
            cy={y}
            r={1.25}
            fill={FILL}
            stroke={STROKE}
            strokeWidth="0.6"
          />
        );
        index += 1;
      }
    }
  }
  return circles;
}

function SquarePrismaticBlockArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-square-prismatic";
  const size = 168;
  const originX = (412 - size) / 2;
  const originY = (219 - size) / 2;
  const cell = size / 3;
  const cells: React.ReactElement[] = [];
  for (let row = 0; row < 3; row += 1) {
    for (let col = 0; col < 3; col += 1) {
      const x = originX + col * cell;
      const y = originY + row * cell;
      const cx = x + cell / 2;
      const cy = y + cell / 2;
      const center = row === 1 && col === 1;
      cells.push(
        <g key={row + "-" + col}>
          <rect
            x={x}
            y={y}
            width={cell}
            height={cell}
            fill={"url(#" + hatchId + ")"}
            stroke={STROKE}
            strokeWidth="1"
          />
          {center ? (
            <g>
              <circle
                cx={cx}
                cy={cy}
                r={16}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="1.2"
              />
              <circle
                cx={cx}
                cy={cy}
                r={11}
                fill="none"
                stroke={STROKE}
                strokeWidth="1"
              />
              <circle
                cx={cx}
                cy={cy}
                r={5}
                fill="none"
                stroke={STROKE}
                strokeWidth="1"
              />
              <line
                x1={cx - 5}
                y1={cy}
                x2={cx + 5}
                y2={cy}
                stroke={STROKE}
                strokeWidth="0.9"
              />
              <line
                x1={cx}
                y1={cy - 5}
                x2={cx}
                y2={cy + 5}
                stroke={STROKE}
                strokeWidth="0.9"
              />
            </g>
          ) : (
            <g>
              <circle
                cx={cx}
                cy={cy}
                r={18}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="1.2"
              />
              <circle
                cx={cx}
                cy={cy}
                r={15}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="0.8"
              />
              {packedChannelCircles(cx, cy, 15)}
            </g>
          )}
        </g>
      );
    }
  }
  return (
    <DraftingFrame>
      <defs>
        <HatchPattern id={hatchId} />
      </defs>
      <rect
        x={originX - 5}
        y={originY - 5}
        width={size + 10}
        height={size + 10}
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      {cells}
    </DraftingFrame>
  );
}

function HexagonalPrismaticBlockArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-hex-prismatic";
  const clipId = "rs-arch-clip-hex-prismatic";
  const bores: React.ReactElement[] = [];
  const pitchX = 22;
  const pitchY = 19;
  let index = 0;
  for (let row = -4; row <= 4; row += 1) {
    for (let col = -5; col <= 5; col += 1) {
      const cx = 206 + col * pitchX + (row % 2 === 0 ? 0 : pitchX / 2);
      const cy = 109.5 + row * pitchY;
      const dx = Math.abs(cx - 206);
      const dy = Math.abs(cy - 109.5);
      if (dx / 78 + dy / 90 > 0.92) {
        continue;
      }
      const large = (row + col) % 2 === 0;
      if (row === 0 && col === 0) {
        bores.push(
          <g key="center">
            <circle
              cx={cx}
              cy={cy}
              r={9}
              fill={FILL}
              stroke={STROKE}
              strokeWidth="1.1"
            />
            <circle
              cx={cx}
              cy={cy}
              r={5}
              fill="none"
              stroke={STROKE}
              strokeWidth="0.9"
            />
          </g>
        );
        continue;
      }
      bores.push(
        <circle
          key={index}
          cx={cx}
          cy={cy}
          r={large ? 5.2 : 2.6}
          fill={FILL}
          stroke={STROKE}
          strokeWidth="0.9"
        />
      );
      index += 1;
    }
  }
  return (
    <DraftingFrame>
      <defs>
        <HatchPattern id={hatchId} />
        <clipPath id={clipId}>
          <polygon points={hexPoints(206, 109.5, 92, false)} />
        </clipPath>
      </defs>
      <polygon
        points={hexPoints(206, 109.5, 92, false)}
        fill={"url(#" + hatchId + ")"}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <g clipPath={"url(#" + clipId + ")"}>{bores}</g>
    </DraftingFrame>
  );
}

const PEBBLES: Array<{ x: number; y: number; r: number; hatch: boolean }> = [
  { x: 176, y: 52, r: 10, hatch: true },
  { x: 198, y: 48, r: 11, hatch: true },
  { x: 222, y: 50, r: 10, hatch: true },
  { x: 244, y: 58, r: 9, hatch: false },
  { x: 160, y: 68, r: 10, hatch: true },
  { x: 182, y: 70, r: 12, hatch: true },
  { x: 206, y: 68, r: 11, hatch: true },
  { x: 230, y: 70, r: 12, hatch: true },
  { x: 252, y: 74, r: 10, hatch: true },
  { x: 148, y: 86, r: 9, hatch: true },
  { x: 168, y: 90, r: 11, hatch: true },
  { x: 192, y: 90, r: 12, hatch: true },
  { x: 216, y: 90, r: 11, hatch: true },
  { x: 240, y: 90, r: 12, hatch: true },
  { x: 262, y: 92, r: 9, hatch: true },
  { x: 142, y: 108, r: 9, hatch: false },
  { x: 162, y: 110, r: 11, hatch: true },
  { x: 186, y: 110, r: 12, hatch: true },
  { x: 210, y: 110, r: 11, hatch: true },
  { x: 234, y: 110, r: 12, hatch: true },
  { x: 258, y: 110, r: 10, hatch: true },
  { x: 150, y: 130, r: 10, hatch: true },
  { x: 172, y: 130, r: 12, hatch: true },
  { x: 196, y: 130, r: 11, hatch: true },
  { x: 220, y: 130, r: 12, hatch: true },
  { x: 244, y: 130, r: 11, hatch: true },
  { x: 264, y: 128, r: 8, hatch: true },
  { x: 160, y: 150, r: 10, hatch: true },
  { x: 182, y: 150, r: 12, hatch: true },
  { x: 206, y: 150, r: 11, hatch: true },
  { x: 230, y: 150, r: 12, hatch: true },
  { x: 252, y: 148, r: 9, hatch: false },
  { x: 174, y: 168, r: 10, hatch: true },
  { x: 198, y: 170, r: 11, hatch: true },
  { x: 222, y: 168, r: 10, hatch: true },
  { x: 244, y: 164, r: 8, hatch: true },
  { x: 190, y: 186, r: 8, hatch: true },
  { x: 212, y: 186, r: 9, hatch: true },
  { x: 136, y: 98, r: 6, hatch: false },
  { x: 274, y: 100, r: 6, hatch: false },
  { x: 138, y: 122, r: 6, hatch: true },
  { x: 272, y: 120, r: 6, hatch: true },
  { x: 206, y: 88, r: 7, hatch: true },
  { x: 206, y: 128, r: 7, hatch: false },
  { x: 188, y: 108, r: 6, hatch: true },
  { x: 226, y: 108, r: 6, hatch: true },
  { x: 154, y: 78, r: 6, hatch: false },
  { x: 258, y: 80, r: 6, hatch: true },
];

function PebbleBedArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-pebble";
  return (
    <DraftingFrame>
      <defs>
        <HatchPattern id={hatchId} />
        <clipPath id="rs-arch-clip-pebble-vessel">
          <circle cx="206" cy="109.5" r="78" />
        </clipPath>
      </defs>
      <circle
        cx="206"
        cy="109.5"
        r="86"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <circle
        cx="206"
        cy="109.5"
        r="80"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.1"
      />
      <g clipPath="url(#rs-arch-clip-pebble-vessel)">
        {PEBBLES.map((pebble, index) => (
          <circle
            key={index}
            cx={pebble.x}
            cy={pebble.y}
            r={pebble.r}
            fill={pebble.hatch ? "url(#" + hatchId + ")" : FILL}
            stroke={STROKE}
            strokeWidth="1"
          />
        ))}
      </g>
    </DraftingFrame>
  );
}

function ConcentricRingsArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-rings";
  const rings: React.ReactElement[] = [];
  for (let i = 0; i < 9; i += 1) {
    const inset = 58 + i * 8.2;
    const size = 219 - inset * 0.92;
    const x = (412 - size) / 2;
    const y = (219 - size) / 2;
    const radius = Math.max(4, 16 - i * 1.2);
    rings.push(
      <rect
        key={i}
        x={x}
        y={y}
        width={size}
        height={size}
        rx={radius}
        fill="none"
        stroke={STROKE}
        strokeWidth={i === 0 ? 1.6 : 1.15}
      />
    );
  }
  return (
    <DraftingFrame>
      <defs>
        <HatchPattern id={hatchId} />
      </defs>
      {rings}
      <rect
        x="168"
        y="72"
        width="76"
        height="76"
        fill={"url(#" + hatchId + ")"}
        stroke={STROKE}
        strokeWidth="1.2"
      />
      <circle
        cx="206"
        cy="110"
        r="28"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.4"
      />
    </DraftingFrame>
  );
}

export const ArchetypeCrossSection: React.FC<{ id: ArchetypeId }> = ({ id }) => {
  if (id === "square_pin_lattice") {
    return <SquarePinLatticeArt />;
  }
  if (id === "hexagonal_pin_lattice") {
    return <HexagonalPinLatticeArt />;
  }
  if (id === "square_prismatic_block_core") {
    return <SquarePrismaticBlockArt />;
  }
  if (id === "hexagonal_prismatic_block_core") {
    return <HexagonalPrismaticBlockArt />;
  }
  if (id === "pebble_bed") {
    return <PebbleBedArt />;
  }
  return <ConcentricRingsArt />;
};
