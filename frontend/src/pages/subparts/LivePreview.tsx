import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { geometryReadyForPreview } from "./validation";
import type { SubpartRecord } from "./subpartTypes";

export interface LivePreviewProps {
  part: SubpartRecord | null;
  mode: "2d" | "3d";
  zoomPct: number;
}

function num(part: SubpartRecord, key: string): number {
  return Number(part.geometry[key]);
}

function Preview2D({ part }: { part: SubpartRecord }): React.ReactElement {
  const w = 640;
  const h = 280;
  if (part.kind === "fuel_pellet") {
    const od = num(part, "outer_diameter_mm");
    const height = num(part, "height_mm");
    const dish = num(part, "dish_depth_mm");
    const scale = Math.min(180 / Math.max(od, 1), 180 / Math.max(height, 1));
    const rw = od * scale;
    const rh = height * scale;
    const dishPx = Math.max(0, dish * scale);
    const cx = 160;
    const top = 40;
    return (
      <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
        <text x="16" y="18" className="rs-subparts-preview-label">
          SECTION A-A
        </text>
        <path
          d={
            "M " +
            (cx - rw / 2) +
            " " +
            (top + dishPx) +
            " Q " +
            cx +
            " " +
            top +
            " " +
            (cx + rw / 2) +
            " " +
            (top + dishPx) +
            " L " +
            (cx + rw / 2) +
            " " +
            (top + rh - dishPx) +
            " Q " +
            cx +
            " " +
            (top + rh) +
            " " +
            (cx - rw / 2) +
            " " +
            (top + rh - dishPx) +
            " Z"
          }
          fill="#d5dce4"
          stroke="#1c2530"
        />
        <text
          x={cx}
          y={top + rh + 22}
          textAnchor="middle"
          className="rs-subparts-preview-dim"
          data-testid="preview-od"
        >
          {"OD " + od + " mm"}
        </text>
        <text x={cx - rw / 2 - 8} y={top + rh / 2} textAnchor="end" className="rs-subparts-preview-dim">
          {height + " mm"}
        </text>
        <circle cx="470" cy="140" r={rw / 2} fill="#d5dce4" stroke="#1c2530" />
        <text x="470" y="250" textAnchor="middle" className="rs-subparts-preview-label">
          END VIEW
        </text>
        <text x="470" y="266" textAnchor="middle" className="rs-subparts-preview-dim">
          {"OD " + od + " mm"}
        </text>
      </svg>
    );
  }

  if (part.kind === "fuel_pin") {
    const pellet = num(part, "pellet_diameter_mm");
    const cladIn = num(part, "clad_inner_diameter_mm");
    const cladOut = num(part, "clad_outer_diameter_mm");
    const scale = 90 / Math.max(cladOut, 1);
    return (
      <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
        <text x="16" y="18" className="rs-subparts-preview-label">
          PIN CROSS-SECTION
        </text>
        <circle cx="200" cy="140" r={(cladOut / 2) * scale} fill="#c5cdd6" stroke="#1c2530" />
        <circle cx="200" cy="140" r={(cladIn / 2) * scale} fill="#eef2f6" stroke="#1c2530" />
        <circle cx="200" cy="140" r={(pellet / 2) * scale} fill="#b7c3d0" stroke="#1c2530" />
        <text x="320" y="90" className="rs-subparts-preview-dim">
          {"Pellet " + pellet + " mm"}
        </text>
        <text x="320" y="110" className="rs-subparts-preview-dim">
          {"Clad ID " + cladIn + " mm"}
        </text>
        <text x="320" y="130" className="rs-subparts-preview-dim">
          {"Clad OD " + cladOut + " mm"}
        </text>
      </svg>
    );
  }

  if (part.kind === "pebble") {
    const pebble = num(part, "pebble_diameter_mm");
    const zone = num(part, "fuel_zone_diameter_mm");
    const scale = 90 / Math.max(pebble, 1);
    return (
      <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
        <text x="16" y="18" className="rs-subparts-preview-label">
          SECTION A-A
        </text>
        <circle cx="200" cy="140" r={(pebble / 2) * scale} fill="#d5dce4" stroke="#1c2530" />
        <circle cx="200" cy="140" r={(zone / 2) * scale} fill="#b7c3d0" stroke="#1c2530" />
        <text x="200" y="250" textAnchor="middle" className="rs-subparts-preview-dim">
          {"OD " + pebble + " mm"}
        </text>
        <text x="360" y="140" className="rs-subparts-preview-dim">
          {"Fuel zone " + zone + " mm"}
        </text>
      </svg>
    );
  }

  if (part.kind === "prismatic_block") {
    const flats = num(part, "across_flats_mm");
    const pitch = num(part, "hole_pitch_mm");
    const fuel = num(part, "fuel_hole_diameter_mm");
    const coolant = num(part, "coolant_hole_diameter_mm");
    const hexR = 100;
    const points: string[] = [];
    for (let i = 0; i < 6; i += 1) {
      const a = (Math.PI / 180) * (60 * i - 30);
      points.push(320 + hexR * Math.cos(a) + "," + (140 + hexR * Math.sin(a)));
    }
    const holes: React.ReactElement[] = [];
    const pitchPx = (pitch / flats) * hexR * 1.6;
    const fuelR = Math.max(1.5, (fuel / flats) * hexR * 0.8);
    const coolR = Math.max(1.5, (coolant / flats) * hexR * 0.8);
    let n = 0;
    for (let row = -3; row <= 3; row += 1) {
      for (let col = -3; col <= 3; col += 1) {
        const x = 320 + col * pitchPx + (row % 2 === 0 ? 0 : pitchPx / 2);
        const y = 140 + row * pitchPx * 0.866;
        const dx = x - 320;
        const dy = y - 140;
        if (dx * dx + dy * dy > (hexR - 10) * (hexR - 10)) {
          continue;
        }
        const coolantHole = n % 3 === 0;
        holes.push(
          <circle
            key={row + ":" + col}
            cx={x}
            cy={y}
            r={coolantHole ? coolR : fuelR}
            fill={coolantHole ? "#eef2f6" : "#9aabbc"}
            stroke="#1c2530"
          />
        );
        n += 1;
      }
    }
    return (
      <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
        <text x="16" y="18" className="rs-subparts-preview-label">
          END VIEW
        </text>
        <polygon points={points.join(" ")} fill="#d5dce4" stroke="#1c2530" />
        {holes}
        <text x="320" y="262" textAnchor="middle" className="rs-subparts-preview-dim">
          {"Across flats " + flats + " mm"}
        </text>
      </svg>
    );
  }

  if (part.kind === "control_rod") {
    const absorber = num(part, "absorber_od_mm");
    const clad = num(part, "clad_od_mm");
    const scale = 90 / Math.max(clad, 1);
    return (
      <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
        <text x="16" y="18" className="rs-subparts-preview-label">
          SECTION A-A
        </text>
        <circle cx="200" cy="140" r={(clad / 2) * scale} fill="#c5cdd6" stroke="#1c2530" />
        <circle cx="200" cy="140" r={(absorber / 2) * scale} fill="#8f9eae" stroke="#1c2530" />
        <text x="320" y="120" className="rs-subparts-preview-dim">
          {"Absorber OD " + absorber + " mm"}
        </text>
        <text x="320" y="140" className="rs-subparts-preview-dim">
          {"Clad OD " + clad + " mm"}
        </text>
      </svg>
    );
  }

  const od = num(part, "drum_od_mm");
  const arc = num(part, "absorber_arc_deg");
  const thickness = num(part, "absorber_thickness_mm");
  const angle = Number(part.rotationAngleDeg);
  const r = 90;
  const inner = r * (1 - (2 * thickness) / Math.max(od, 1));
  const start = ((Number.isFinite(angle) ? angle : 0) - 90) * (Math.PI / 180);
  const end = start + (arc * Math.PI) / 180;
  const x1 = 200 + r * Math.cos(start);
  const y1 = 140 + r * Math.sin(start);
  const x2 = 200 + r * Math.cos(end);
  const y2 = 140 + r * Math.sin(end);
  const large = arc > 180 ? 1 : 0;
  return (
    <svg viewBox={"0 0 " + w + " " + h} className="rs-subparts-preview-svg" data-testid="preview-2d">
      <text x="16" y="18" className="rs-subparts-preview-label">
        PLAN VIEW
      </text>
      <circle cx="200" cy="140" r={r} fill="#d5dce4" stroke="#1c2530" />
      <path
        d={
          "M " +
          x1 +
          " " +
          y1 +
          " A " +
          r +
          " " +
          r +
          " 0 " +
          large +
          " 1 " +
          x2 +
          " " +
          y2 +
          " L " +
          (200 + inner * Math.cos(end)) +
          " " +
          (140 + inner * Math.sin(end)) +
          " A " +
          inner +
          " " +
          inner +
          " 0 " +
          large +
          " 0 " +
          (200 + inner * Math.cos(start)) +
          " " +
          (140 + inner * Math.sin(start)) +
          " Z"
        }
        fill="#6f7f90"
        stroke="#1c2530"
      />
      <text x="320" y="120" className="rs-subparts-preview-dim">
        {"OD " + od + " mm"}
      </text>
      <text x="320" y="140" className="rs-subparts-preview-dim">
        {"Absorber arc " + arc + " deg"}
      </text>
      {Number.isFinite(angle) ? (
        <text x="320" y="160" className="rs-subparts-preview-dim">
          {"Rotation " + angle + " deg"}
        </text>
      ) : null}
    </svg>
  );
}

function Preview3D({ part }: { part: SubpartRecord }): React.ReactElement {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) {
      return;
    }
    const width = host.clientWidth || 480;
    const height = host.clientHeight || 260;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#fbfcfd");
    const camera = new THREE.PerspectiveCamera(35, width / height, 0.1, 100);
    camera.position.set(2.4, 1.8, 2.6);
    camera.lookAt(0, 0, 0);
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch {
      host.textContent = "3D preview requires WebGL.";
      return;
    }
    renderer.setSize(width, height);
    host.replaceChildren(renderer.domElement);

    const material = new THREE.MeshStandardMaterial({ color: "#9aabbc" });
    let mesh: THREE.Mesh;
    if (part.kind === "fuel_pellet") {
      const od = num(part, "outer_diameter_mm");
      const heightMm = num(part, "height_mm");
      mesh = new THREE.Mesh(
        new THREE.CylinderGeometry(0.6, 0.6, Math.max(0.2, (heightMm / Math.max(od, 1)) * 1.2), 32),
        material
      );
    } else if (part.kind === "pebble") {
      mesh = new THREE.Mesh(new THREE.SphereGeometry(0.8, 32, 24), material);
    } else if (part.kind === "prismatic_block") {
      mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.8, 0.8, 1.4, 6), material);
    } else if (part.kind === "control_drum") {
      mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.8, 0.8, 0.7, 32), material);
    } else {
      const lengthKey = part.kind === "control_rod" ? "absorber_length_mm" : "height_mm";
      const odKey =
        part.kind === "control_rod"
          ? "clad_od_mm"
          : part.kind === "fuel_pin"
            ? "clad_outer_diameter_mm"
            : "outer_diameter_mm";
      const od = num(part, odKey);
      const length = num(part, lengthKey);
      mesh = new THREE.Mesh(
        new THREE.CylinderGeometry(0.25, 0.25, Math.max(0.4, (length / Math.max(od, 1)) * 0.4), 24),
        material
      );
    }
    scene.add(mesh);
    scene.add(new THREE.AmbientLight("#ffffff", 0.7));
    const light = new THREE.DirectionalLight("#ffffff", 0.8);
    light.position.set(2, 3, 4);
    scene.add(light);
    renderer.render(scene, camera);

    return () => {
      renderer.dispose();
      host.replaceChildren();
    };
  }, [part]);

  return <div ref={hostRef} className="rs-subparts-preview-3d" data-testid="preview-3d" />;
}

export const LivePreview: React.FC<LivePreviewProps> = ({ part, mode, zoomPct }) => {
  if (!part) {
    return (
      <div className="rs-subparts-preview-empty" data-testid="preview-empty">
        Create a sub-part to preview its geometry.
      </div>
    );
  }
  if (!geometryReadyForPreview(part)) {
    return (
      <div className="rs-subparts-preview-empty" data-testid="preview-empty">
        Enter geometry values to render this sub-part.
      </div>
    );
  }
  return (
    <div
      className="rs-subparts-preview-stage"
      style={{ transform: "scale(" + zoomPct / 100 + ")" }}
      data-preview-kind={part.kind}
    >
      {mode === "2d" ? <Preview2D part={part} /> : <Preview3D part={part} />}
    </div>
  );
};
