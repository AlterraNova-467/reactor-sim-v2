import React from "react";
import type { ArchetypeId } from "./archetypeCatalog";

const STROKE = "#3d4a58";
const STROKE_SOFT = "#6a7684";
const FILL = "#f8fafc";
const HATCH = "#5f6d7b";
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

function HatchPattern({
  id,
  cross,
}: {
  id: string;
  cross?: boolean;
}): React.ReactElement {
  return (
    <pattern
      id={id}
      patternUnits="userSpaceOnUse"
      width="3.4"
      height="3.4"
      patternTransform="rotate(38)"
    >
      <line x1="0" y1="0" x2="0" y2="3.4" stroke={HATCH} strokeWidth="0.85" />
      {cross ? (
        <line x1="0" y1="0" x2="3.4" y2="0" stroke={HATCH} strokeWidth="0.85" />
      ) : null}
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
  const pitch = 16.6;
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
            r={12.2}
            fill={FILL}
            stroke={STROKE}
            strokeWidth="1.7"
          />
        );
        continue;
      }
      pins.push(
        <Pin
          key={key}
          cx={cx}
          cy={cy}
          r={5.5}
          instrument={instrument.has(key)}
        />
      );
    }
  }
  return (
    <DraftingFrame>
      <rect
        x="112"
        y="14"
        width="188"
        height="191"
        rx="12"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <rect
        x="118"
        y="20"
        width="176"
        height="179"
        rx="8"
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
  const pitch = 11.4;
  const rowPitch = pitch * Math.sqrt(3) * 0.5;
  const rows = 15;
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
    "14,0",
    "3,0",
    "9,0",
    "11,0",
    "6,1",
    "6,-1",
    "7,2",
    "7,-2",
  ]);
  for (let row = 0; row < rows; row += 1) {
    const q = row - 7;
    const cols = 15 - Math.abs(q);
    for (let col = 0; col < cols; col += 1) {
      const r = col - (cols - 1) / 2;
      const cx = 206 + r * pitch;
      const cy = 109.5 + q * rowPitch;
      if (!insidePointyHex(cx, cy, 206, 109.5, 86)) {
        continue;
      }
      pins.push(
        <Pin
          key={row + "-" + col}
          cx={cx}
          cy={cy}
          r={3.7}
          instrument={instrument.has(row + "," + Math.round(r))}
        />
      );
    }
  }
  return (
    <DraftingFrame>
      <defs>
        <clipPath id={clipId}>
          <polygon points={hexPoints(206, 109.5, 88, true)} />
        </clipPath>
      </defs>
      <polygon
        points={hexPoints(206, 109.5, 100, true)}
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <polygon
        points={hexPoints(206, 109.5, 94, true)}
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
  const size = 186;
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
                r={18}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="1.2"
              />
              <circle
                cx={cx}
                cy={cy}
                r={12.5}
                fill="none"
                stroke={STROKE}
                strokeWidth="1"
              />
              <circle
                cx={cx}
                cy={cy}
                r={5.5}
                fill="none"
                stroke={STROKE}
                strokeWidth="1"
              />
              <line
                x1={cx - 5.5}
                y1={cy}
                x2={cx + 5.5}
                y2={cy}
                stroke={STROKE}
                strokeWidth="0.9"
              />
              <line
                x1={cx}
                y1={cy - 5.5}
                x2={cx}
                y2={cy + 5.5}
                stroke={STROKE}
                strokeWidth="0.9"
              />
            </g>
          ) : (
            <g>
              <circle
                cx={cx}
                cy={cy}
                r={20}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="1.2"
              />
              <circle
                cx={cx}
                cy={cy}
                r={16.5}
                fill={FILL}
                stroke={STROKE}
                strokeWidth="0.8"
              />
              {packedChannelCircles(cx, cy, 16.5)}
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

function insideFlatHex(
  x: number,
  y: number,
  cx: number,
  cy: number,
  radius: number
): boolean {
  const dx = Math.abs(x - cx);
  const dy = Math.abs(y - cy);
  const halfHeight = (radius * Math.sqrt(3)) / 2;
  if (dx > radius || dy > halfHeight) {
    return false;
  }
  return dx <= radius - dy / Math.sqrt(3);
}

function HexagonalPrismaticBlockArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-hex-prismatic";
  const clipId = "rs-arch-clip-hex-prismatic";
  const bores: React.ReactElement[] = [];
  const pitch = 16.4;
  const rowPitch = pitch * Math.sqrt(3) * 0.5;
  let index = 0;
  for (let row = -6; row <= 6; row += 1) {
    for (let col = -7; col <= 7; col += 1) {
      const cx = 206 + col * pitch + (row % 2 === 0 ? 0 : pitch / 2);
      const cy = 109.5 + row * rowPitch;
      if (!insideFlatHex(cx, cy, 206, 109.5, 86)) {
        continue;
      }
      const large = (row + col) % 2 === 0;
      if (row === 0 && col === 0) {
        bores.push(
          <g key="center">
            <circle
              cx={cx}
              cy={cy}
              r={8.4}
              fill={FILL}
              stroke={STROKE}
              strokeWidth="1.15"
            />
            <circle
              cx={cx}
              cy={cy}
              r={5.2}
              fill="none"
              stroke={STROKE}
              strokeWidth="0.95"
            />
            <circle
              cx={cx}
              cy={cy}
              r={2.2}
              fill="none"
              stroke={STROKE}
              strokeWidth="0.85"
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
          r={large ? 5.1 : 2.5}
          fill={FILL}
          stroke={STROKE}
          strokeWidth="0.95"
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
          <polygon points={hexPoints(206, 109.5, 96, false)} />
        </clipPath>
      </defs>
      <polygon
        points={hexPoints(206, 109.5, 100, false)}
        fill={"url(#" + hatchId + ")"}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <g clipPath={"url(#" + clipId + ")"}>{bores}</g>
    </DraftingFrame>
  );
}

const PEBBLES: Array<{ x: number; y: number; r: number; hatch: boolean }> = [
  { x: 168, y: 46, r: 11, hatch: true },
  { x: 192, y: 42, r: 12, hatch: true },
  { x: 218, y: 44, r: 11, hatch: true },
  { x: 242, y: 50, r: 10, hatch: true },
  { x: 154, y: 64, r: 11, hatch: true },
  { x: 178, y: 66, r: 13, hatch: true },
  { x: 204, y: 64, r: 12, hatch: true },
  { x: 230, y: 66, r: 13, hatch: true },
  { x: 254, y: 70, r: 11, hatch: false },
  { x: 142, y: 84, r: 10, hatch: true },
  { x: 164, y: 88, r: 12, hatch: true },
  { x: 190, y: 88, r: 13, hatch: true },
  { x: 216, y: 88, r: 12, hatch: true },
  { x: 242, y: 88, r: 13, hatch: true },
  { x: 266, y: 90, r: 10, hatch: true },
  { x: 136, y: 106, r: 10, hatch: false },
  { x: 158, y: 110, r: 12, hatch: true },
  { x: 184, y: 110, r: 13, hatch: true },
  { x: 210, y: 110, r: 12, hatch: true },
  { x: 236, y: 110, r: 13, hatch: true },
  { x: 262, y: 110, r: 11, hatch: true },
  { x: 142, y: 130, r: 11, hatch: true },
  { x: 166, y: 132, r: 13, hatch: true },
  { x: 192, y: 132, r: 12, hatch: true },
  { x: 218, y: 132, r: 13, hatch: true },
  { x: 244, y: 132, r: 12, hatch: true },
  { x: 268, y: 128, r: 9, hatch: true },
  { x: 154, y: 152, r: 11, hatch: true },
  { x: 178, y: 154, r: 13, hatch: true },
  { x: 204, y: 154, r: 12, hatch: true },
  { x: 230, y: 154, r: 13, hatch: true },
  { x: 254, y: 150, r: 10, hatch: false },
  { x: 168, y: 172, r: 11, hatch: true },
  { x: 194, y: 174, r: 12, hatch: true },
  { x: 220, y: 172, r: 11, hatch: true },
  { x: 244, y: 168, r: 9, hatch: true },
  { x: 186, y: 190, r: 9, hatch: true },
  { x: 210, y: 190, r: 10, hatch: true },
  { x: 132, y: 96, r: 7, hatch: false },
  { x: 278, y: 98, r: 7, hatch: false },
  { x: 134, y: 120, r: 7, hatch: true },
  { x: 276, y: 118, r: 7, hatch: true },
  { x: 206, y: 86, r: 8, hatch: true },
  { x: 206, y: 132, r: 8, hatch: false },
  { x: 186, y: 108, r: 7, hatch: true },
  { x: 228, y: 108, r: 7, hatch: true },
  { x: 148, y: 74, r: 7, hatch: false },
  { x: 262, y: 76, r: 7, hatch: true },
  { x: 148, y: 144, r: 7, hatch: true },
  { x: 262, y: 142, r: 7, hatch: true },
];

function PebbleBedArt(): React.ReactElement {
  const hatchId = "rs-arch-hatch-pebble";
  return (
    <DraftingFrame>
      <defs>
        <HatchPattern id={hatchId} cross />
        <clipPath id="rs-arch-clip-pebble-vessel">
          <circle cx="206" cy="109.5" r="86" />
        </clipPath>
      </defs>
      <circle
        cx="206"
        cy="109.5"
        r="94"
        fill={FILL}
        stroke={STROKE}
        strokeWidth="1.6"
      />
      <circle
        cx="206"
        cy="109.5"
        r="88"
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
  for (let i = 0; i < 13; i += 1) {
    const inset = 18 + i * 6.4;
    const size = 196 - inset;
    const x = (412 - size) / 2;
    const y = (219 - size) / 2;
    const radius = Math.max(5, 18 - i * 0.9);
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
        strokeWidth={i === 0 ? 1.6 : 1.1}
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
        x="162"
        y="66"
        width="88"
        height="88"
        fill={"url(#" + hatchId + ")"}
        stroke={STROKE}
        strokeWidth="1.2"
      />
      <circle
        cx="206"
        cy="110"
        r="32"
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
