/**
 * Computed Step 3B preview geometry. The SVG renderer and the overlap test
 * share these coordinates. Other-combination layouts stay preliminary (OQ-1).
 */

import {
  isReferencePreview,
  processLoopLabels,
  type HeatRejectionId,
  type HxStageId,
  type PowerCycleId,
} from "./cycleCatalog";

export interface Box {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PreviewLabel extends Box {
  text: string;
  anchor: "start" | "middle";
  baseline: number;
  textX: number;
  fill: string;
  weight: number;
  mono?: boolean;
}

export interface PreviewLoop {
  id: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
  path?: string;
  labelBox: PreviewLabel;
}

export interface PreviewSymbol extends Box {
  kind:
    | "reactor"
    | "hx"
    | "turbine"
    | "generator"
    | "condenser"
    | "pump"
    | "heat-sink"
    | "hrsg";
  label?: string;
  heat?: HeatRejectionId;
  direction?: "left" | "up";
}

export interface PreviewPipe {
  d: string;
  color: string;
}

export interface PreviewLayout {
  kind: "reference" | "preliminary";
  loops: PreviewLoop[];
  labels: PreviewLabel[];
  symbols: PreviewSymbol[];
  pipes: PreviewPipe[];
  arrows: { x: number; y: number; dir: "right" | "left" | "down" | "up"; color: string }[];
  shaft?: { x1: number; y1: number; x2: number; y2: number };
}

const LOOP_CHAR = 6.4;
const SANS_CHAR = 5.9;
const LABEL_H = 12;

export function boxesIntersect(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

function labelBox(
  id: string,
  text: string,
  textX: number,
  baseline: number,
  anchor: "start" | "middle",
  fill: string,
  weight: number,
  mono = false
): PreviewLabel {
  const tracking = mono ? Math.max(0, text.length - 1) * 0.6 : 0;
  const w = Math.max(12, text.length * (mono ? LOOP_CHAR : SANS_CHAR) + tracking);
  const x = anchor === "middle" ? textX - w / 2 : textX;
  return {
    id,
    text,
    anchor,
    baseline,
    textX,
    fill,
    weight,
    mono,
    x,
    y: baseline - 10,
    w,
    h: LABEL_H,
  };
}

function loopLabel(
  loopId: string,
  text: string,
  x: number,
  y: number,
  place: "top" | "bottom"
): PreviewLabel {
  const baseline = place === "top" ? y + 4 : y - 4;
  return labelBox("loop-" + loopId, text, x + 12, baseline, "start", "#4E5C6C", 600, true);
}

function makeLoop(
  id: string,
  label: string,
  x: number,
  y: number,
  w: number,
  h: number,
  place: "top" | "bottom" = "top",
  path?: string
): PreviewLoop {
  return {
    id,
    label,
    x,
    y,
    w,
    h,
    path,
    labelBox: loopLabel(id, label, x, place === "top" ? y : y + h, place),
  };
}

function hxCountOf(hx: HxStageId): number {
  return hx === 3 ? 3 : hx;
}

function legendLabels(): PreviewLabel[] {
  const items = ["Hot", "Warm", "Cooled", "Cold"];
  return items.map((text, index) =>
    labelBox("legend-" + text, text, 58 + index * 64, 473, "start", "#1C2530", 500)
  );
}

function heatSinkBox(x: number, y: number, heat: HeatRejectionId): PreviewSymbol {
  return {
    id: "heat-sink",
    kind: "heat-sink",
    heat,
    x,
    y,
    w: 88,
    h: heat === "cooling_tower" ? 80 : 72,
  };
}

function referenceLayout(heat: HeatRejectionId): PreviewLayout {
  const loops = [
    makeLoop("primary", "PRIMARY LOOP", 18, 27, 266, 334),
    makeLoop(
      "power",
      "POWER LOOP",
      289,
      27,
      513,
      334,
      "top",
      "M289 27 H802 V277 H466 V361 H289 Z"
    ),
    makeLoop("cooling", "COOLING LOOP", 474, 277, 320, 198, "bottom"),
  ];
  const symbols: PreviewSymbol[] = [
    { id: "reactor", kind: "reactor", x: 35, y: 76, w: 96, h: 240 },
    { id: "hx1", kind: "hx", label: "HX1", x: 229, y: 106, w: 108, h: 180 },
    { id: "turbine", kind: "turbine", label: "Turbine", x: 575, y: 68, w: 96, h: 96 },
    { id: "generator", kind: "generator", x: 727, y: 88, w: 56, h: 56 },
    { id: "condenser", kind: "condenser", x: 487, y: 244, w: 272, h: 64 },
    { id: "pump-primary", kind: "pump", label: "Primary Pump", direction: "left", x: 161, y: 260, w: 32, h: 32 },
    { id: "pump-feed", kind: "pump", label: "Feed Pump", direction: "left", x: 399, y: 260, w: 32, h: 32 },
    { id: "pump-cooling", kind: "pump", label: "Cooling Pump", direction: "up", x: 495, y: 338, w: 32, h: 32 },
    heatSinkBox(579, 348, heat),
  ];
  const labels: PreviewLabel[] = [
    ...loops.map((loop) => loop.labelBox),
    labelBox("reactor", "Reactor", 83, 334, "middle", "#1C2530", 600),
    labelBox("hx1", "HX1", 283, 304, "middle", "#1C2530", 600),
    labelBox("turbine", "Turbine", 623, 60, "middle", "#1C2530", 600),
    labelBox("generator", "Generator", 755, 80, "middle", "#1C2530", 600),
    labelBox("generator-g", "G", 755, 120, "middle", "#1C2530", 500),
    labelBox("condenser", "Condenser", 623, 236, "middle", "#1C2530", 600),
    labelBox("pump-primary", "Primary Pump", 177, 306, "middle", "#46515E", 500),
    labelBox("pump-feed", "Feed Pump", 415, 306, "middle", "#46515E", 500),
    labelBox("pump-cooling", "Cooling Pump", 511, 330, "middle", "#46515E", 500),
    labelBox("heat-sink", "Heat Sink", 623, heat === "cooling_tower" ? 444 : 436, "middle", "#1C2530", 600),
    ...legendLabels(),
  ];
  return {
    kind: "reference",
    loops,
    labels,
    symbols,
    pipes: [
      { d: "M131 116 H229", color: "var(--rs-flow-hot)" },
      { d: "M229 276 H193", color: "var(--rs-flow-warm)" },
      { d: "M161 276 H131 V216", color: "var(--rs-flow-warm)" },
      { d: "M337 116 H575", color: "var(--rs-flow-steam)" },
      { d: "M623 164 V244", color: "var(--rs-flow-exhaust)" },
      { d: "M487 276 H431", color: "var(--rs-flow-condensate)" },
      { d: "M399 276 H337 V226", color: "var(--rs-flow-condensate)" },
      { d: "M759 276 H792 V388 H667", color: "var(--rs-flow-cooled)" },
      { d: "M595 388 H527", color: "var(--rs-flow-cold)" },
      { d: "M511 338 V300", color: "var(--rs-flow-cold)" },
    ],
    arrows: [
      { x: 221, y: 116, dir: "right", color: "var(--rs-flow-hot)" },
      { x: 131, y: 208, dir: "up", color: "var(--rs-flow-warm)" },
      { x: 567, y: 116, dir: "right", color: "var(--rs-flow-steam)" },
      { x: 623, y: 236, dir: "down", color: "var(--rs-flow-exhaust)" },
      { x: 337, y: 218, dir: "up", color: "var(--rs-flow-condensate)" },
      { x: 680, y: 388, dir: "left", color: "var(--rs-flow-cooled)" },
      { x: 511, y: 322, dir: "up", color: "var(--rs-flow-cold)" },
    ],
    shaft: { x1: 671, y1: 116, x2: 727, y2: 116 },
  };
}

function preliminaryLayout(
  cycle: PowerCycleId,
  hx: HxStageId,
  heat: HeatRejectionId
): PreviewLayout {
  const processLabels = processLoopLabels(hx);
  const n = hxCountOf(hx);
  const loopW = (802 - 16) / processLabels.length;
  const loops: PreviewLoop[] = processLabels.map((label, index) =>
    makeLoop(
      "process-" + String(index),
      label,
      16 + index * loopW,
      22,
      loopW - 4,
      300
    )
  );
  loops.push(makeLoop("cooling", "COOLING LOOP", 400, 348, 402, 118, "bottom"));

  const hxW = n >= 3 ? 62 : n === 2 ? 72 : 86;
  const hxH = 120;
  const hxY = 92;
  const hxGap = 12;
  const hxStart = 140;
  const hxXs = Array.from({ length: n }, (_, index) => hxStart + index * (hxW + hxGap));
  const lastHxRight = n === 0 ? 124 : hxXs[n - 1] + hxW;

  const symbols: PreviewSymbol[] = [
    { id: "reactor", kind: "reactor", x: 28, y: 56, w: 96, h: 240 },
  ];
  const labels: PreviewLabel[] = [
    ...loops.map((loop) => loop.labelBox),
    labelBox("reactor", "Reactor", 76, 314, "middle", "#1C2530", 600),
  ];
  const pipes: PreviewPipe[] = [];
  const arrows: PreviewLayout["arrows"] = [];

  hxXs.forEach((x, index) => {
    const id = "hx" + String(index + 1);
    symbols.push({ id, kind: "hx", label: "HX" + String(index + 1), x, y: hxY, w: hxW, h: hxH });
    labels.push(labelBox(id, "HX" + String(index + 1), x + hxW / 2, hxY + hxH + 16, "middle", "#1C2530", 600));
    if (index > 0) {
      pipes.push({ d: `M${x - hxGap} 116 H${x}`, color: "var(--rs-flow-steam)" });
    }
  });

  if (n > 0) {
    pipes.push({ d: `M124 116 H${hxStart}`, color: "var(--rs-flow-hot)" });
    arrows.push({ x: hxStart - 8, y: 116, dir: "right", color: "var(--rs-flow-hot)" });
    pipes.push({ d: `M${hxStart} 200 H156 V248 H124`, color: "var(--rs-flow-warm)" });
    symbols.push({
      id: "pump-primary",
      kind: "pump",
      label: "Primary Pump",
      direction: "left",
      x: 148,
      y: 232,
      w: 32,
      h: 32,
    });
    labels.push(labelBox("pump-primary", "Primary Pump", 164, 278, "middle", "#46515E", 500));
  } else {
    pipes.push({ d: "M180 248 H124 V216", color: "var(--rs-flow-warm)" });
    symbols.push({
      id: "pump-circ",
      kind: "pump",
      label: "Circulating Pump",
      direction: "left",
      x: 148,
      y: 232,
      w: 32,
      h: 32,
    });
    labels.push(labelBox("pump-circ", "Circulating Pump", 186, 252, "start", "#46515E", 500));
  }

  const powerX = Math.max(lastHxRight + 28, cycle === "combined" ? 430 : 470);
  let shaft: PreviewLayout["shaft"];

  if (cycle === "combined") {
    const gasX = 548;
    const hrsgX = Math.min(gasX - 78, Math.max(lastHxRight + 16, 300));
    const steamX = gasX;
    symbols.push({ id: "hrsg", kind: "hrsg", label: "HRSG", x: hrsgX, y: 78, w: 56, h: 128 });
    labels.push(labelBox("hrsg", "HRSG", hrsgX + 28, 222, "middle", "#1C2530", 600));
    symbols.push({
      id: "gas-turbine",
      kind: "turbine",
      label: "Gas Turbine",
      x: gasX,
      y: 50,
      w: 80,
      h: 68,
    });
    labels.push(labelBox("gas-turbine", "Gas Turbine", gasX + 40, 42, "middle", "#1C2530", 600));
    symbols.push({
      id: "steam-turbine",
      kind: "turbine",
      label: "Steam Turbine",
      x: steamX,
      y: 148,
      w: 80,
      h: 68,
    });
    labels.push(labelBox("steam-turbine", "Steam Turbine", steamX + 40, 140, "middle", "#1C2530", 600));
    symbols.push({ id: "generator", kind: "generator", x: gasX + 108, y: 62, w: 56, h: 56 });
    labels.push(labelBox("generator", "Generator", gasX + 136, 54, "middle", "#1C2530", 600));
    labels.push(labelBox("generator-g", "G", gasX + 136, 94, "middle", "#1C2530", 500));
    shaft = { x1: gasX + 80, y1: 84, x2: gasX + 108, y2: 84 };
    symbols.push({
      id: "compressor",
      kind: "pump",
      label: "Compressor",
      direction: "left",
      x: hrsgX,
      y: 248,
      w: 32,
      h: 32,
    });
    labels.push(labelBox("compressor", "Compressor", hrsgX + 16, 294, "middle", "#46515E", 500));
    symbols.push({ id: "condenser", kind: "condenser", x: gasX - 20, y: 236, w: 272, h: 64 });
    labels.push(labelBox("condenser", "Condenser", gasX + 116, 228, "middle", "#1C2530", 600));
    symbols.push({
      id: "pump-feed",
      kind: "pump",
      label: "Feed Pump",
      direction: "left",
      x: gasX - 96,
      y: 252,
      w: 32,
      h: 32,
    });
    labels.push(labelBox("pump-feed", "Feed Pump", gasX - 80, 298, "middle", "#46515E", 500));

    if (n > 0) {
      pipes.push({ d: `M${lastHxRight} 116 H${hrsgX}`, color: "var(--rs-flow-steam)" });
    } else {
      pipes.push({ d: `M124 116 H${hrsgX}`, color: "var(--rs-flow-hot)" });
    }
    pipes.push({ d: `M${hrsgX + 56} 100 H${gasX}`, color: "var(--rs-flow-steam)" });
    pipes.push({ d: `M${hrsgX + 56} 150 H${steamX}`, color: "var(--rs-flow-steam)" });
    pipes.push({ d: `M${gasX + 40} 118 V148`, color: "var(--rs-flow-exhaust)" });
    pipes.push({ d: `M${steamX + 40} 216 V236`, color: "var(--rs-flow-exhaust)" });
    pipes.push({ d: `M${gasX - 20} 268 H${gasX - 46} V268`, color: "var(--rs-flow-condensate)" });
    pipes.push({
      d: n > 0 ? `M${gasX - 96} 268 H${hrsgX} V206` : `M${gasX - 96} 268 H124 V216`,
      color: "var(--rs-flow-condensate)",
    });
    pipes.push({ d: `M${gasX + 40} 118 V248 H${hrsgX + 32}`, color: "var(--rs-flow-exhaust)" });
    pipes.push({ d: `M${hrsgX} 264 H180 V216 H124`, color: "var(--rs-flow-warm)" });
  } else {
    const turbineLabel = "Turbine";
    symbols.push({
      id: "turbine",
      kind: "turbine",
      label: turbineLabel,
      x: powerX,
      y: 48,
      w: 96,
      h: 96,
    });
    labels.push(labelBox("turbine", turbineLabel, powerX + 48, 40, "middle", "#1C2530", 600));
    symbols.push({ id: "generator", kind: "generator", x: Math.min(732, powerX + 124), y: 68, w: 56, h: 56 });
    labels.push(
      labelBox("generator", "Generator", Math.min(760, powerX + 152), 60, "middle", "#1C2530", 600)
    );
    labels.push(labelBox("generator-g", "G", Math.min(760, powerX + 152), 100, "middle", "#1C2530", 500));
    shaft = {
      x1: powerX + 96,
      y1: 96,
      x2: Math.min(732, powerX + 124),
      y2: 96,
    };
    if (n > 0) {
      pipes.push({ d: `M${lastHxRight} 116 H${powerX}`, color: "var(--rs-flow-steam)" });
    } else {
      pipes.push({ d: `M124 116 H${powerX}`, color: "var(--rs-flow-hot)" });
    }
    arrows.push({
      x: powerX - 8,
      y: 116,
      dir: "right",
      color: n > 0 ? "var(--rs-flow-steam)" : "var(--rs-flow-hot)",
    });

    if (cycle === "brayton") {
      symbols.push({
        id: "compressor",
        kind: "pump",
        label: "Compressor",
        direction: "left",
        x: Math.max(320, lastHxRight + 24),
        y: 232,
        w: 32,
        h: 32,
      });
      labels.push(
        labelBox(
          "compressor",
          "Compressor",
          Math.max(336, lastHxRight + 40),
          278,
          "middle",
          "#46515E",
          500
        )
      );
      pipes.push({
        d: `M${powerX + 48} 144 V248 H${Math.max(352, lastHxRight + 56)}`,
        color: "var(--rs-flow-exhaust)",
      });
      pipes.push({
        d: `M${Math.max(320, lastHxRight + 24)} 248 H180 V216 H124`,
        color: "var(--rs-flow-warm)",
      });
    } else {
      const condenserX = Math.min(500, Math.max(powerX - 70, lastHxRight + 24));
      symbols.push({ id: "condenser", kind: "condenser", x: condenserX, y: 214, w: 272, h: 64 });
      labels.push(labelBox("condenser", "Condenser", condenserX + 136, 206, "middle", "#1C2530", 600));
      symbols.push({
        id: "pump-feed",
        kind: "pump",
        label: "Feed Pump",
        direction: "left",
        x: condenserX - 64,
        y: 232,
        w: 32,
        h: 32,
      });
      labels.push(labelBox("pump-feed", "Feed Pump", condenserX - 48, 278, "middle", "#46515E", 500));
      pipes.push({ d: `M${powerX + 48} 144 V214`, color: "var(--rs-flow-exhaust)" });
      pipes.push({ d: `M${condenserX} 246 H${condenserX - 32} V248`, color: "var(--rs-flow-condensate)" });
      pipes.push({
        d: n > 0 ? `M${condenserX - 64} 248 H${lastHxRight} V200` : `M${condenserX - 64} 248 H124 V216`,
        color: "var(--rs-flow-condensate)",
      });
    }
  }

  symbols.push({
    id: "pump-cooling",
    kind: "pump",
    label: "Cooling Pump",
    direction: "up",
    x: 430,
    y: 368,
    w: 32,
    h: 32,
  });
  labels.push(labelBox("pump-cooling", "Cooling Pump", 446, 360, "middle", "#46515E", 500));
  symbols.push(heatSinkBox(560, 362, heat));
  labels.push(
    labelBox("heat-sink", "Heat Sink", 604, heat === "cooling_tower" ? 454 : 446, "middle", "#1C2530", 600)
  );
  pipes.push({ d: "M760 300 H792 V400 H648", color: "var(--rs-flow-cooled)" });
  pipes.push({ d: "M560 400 H478", color: "var(--rs-flow-cold)" });
  pipes.push({ d: "M446 368 V330", color: "var(--rs-flow-cold)" });

  labels.push(...legendLabels());

  return {
    kind: "preliminary",
    loops,
    labels,
    symbols,
    pipes,
    arrows,
    shaft,
  };
}

export function computePreviewLayout(
  cycle: PowerCycleId,
  hx: HxStageId,
  heat: HeatRejectionId
): PreviewLayout {
  if (cycle === "rankine" && hx === 1) {
    return referenceLayout(heat);
  }
  return preliminaryLayout(cycle, hx, heat);
}

export function previewKind(
  cycle: PowerCycleId,
  hx: HxStageId,
  heat: HeatRejectionId
): "reference" | "preliminary" {
  return isReferencePreview(cycle, hx, heat) ? "reference" : "preliminary";
}

export function findLabelOverlaps(layout: PreviewLayout): string[] {
  const problems: string[] = [];
  for (let i = 0; i < layout.labels.length; i += 1) {
    for (let j = i + 1; j < layout.labels.length; j += 1) {
      if (boxesIntersect(layout.labels[i], layout.labels[j])) {
        problems.push(layout.labels[i].id + " overlaps " + layout.labels[j].id);
      }
    }
    if (layout.labels[i].id === "generator-g") {
      continue;
    }
    for (const symbol of layout.symbols) {
      if (boxesIntersect(layout.labels[i], symbol)) {
        problems.push(layout.labels[i].id + " overlaps symbol " + symbol.id);
      }
    }
  }
  return problems;
}
