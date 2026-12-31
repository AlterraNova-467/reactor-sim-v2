import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { SubpartRecord } from "../pages/subparts/subpartTypes";
import type { ViewPreset, ViewerTab } from "../pages/assembly/assemblySession";
import {
  ASSEMBLY_BACKGROUND,
  buildAssemblyScene,
  disposeAssemblyScene,
} from "./buildAssemblyScene";

export interface AssemblyViewerProps {
  parts: SubpartRecord[];
  map: string[][];
  pitchMm: number | null;
  tab: ViewerTab;
  preset: ViewPreset;
  fitSerial: number;
}

function applyPreset(
  camera: THREE.PerspectiveCamera,
  target: THREE.Vector3,
  radius: number,
  zMin: number,
  zMax: number,
  preset: ViewPreset
): void {
  const height = Math.max(zMax - zMin, 1);
  const halfFov = THREE.MathUtils.degToRad(camera.fov) / 2;
  const fitFromHeight = height / 2 / Math.tan(halfFov);
  const fitFromRadius = radius / Math.tan(halfFov);
  const dist = Math.max(fitFromHeight, fitFromRadius, 40) * 1.35;
  const midZ = (zMin + zMax) / 2;
  if (preset === "front") {
    camera.position.set(0, dist, midZ);
  } else if (preset === "top") {
    camera.position.set(0.01, 0.01, zMax + dist);
  } else if (preset === "right") {
    camera.position.set(dist, 0, midZ);
  } else {
    // Keep the iso camera on the unclipped +X/+Y side of the quarter cutaway.
    camera.position.set(dist * 0.72, dist * 0.78, midZ + dist * 0.42);
  }
  camera.near = Math.max(dist / 200, 0.1);
  camera.far = Math.max(dist * 20, 2000);
  camera.updateProjectionMatrix();
  camera.lookAt(target);
}

export const AssemblyViewer: React.FC<AssemblyViewerProps> = ({
  parts,
  map,
  pitchMm,
  tab,
  preset,
  fitSerial,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) {
      return;
    }
    const width = Math.max(host.clientWidth, 1);
    const height = Math.max(host.clientHeight, 1);
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    } catch {
      host.textContent = "3D viewer requires WebGL.";
      return;
    }
    if (!renderer.getContext()) {
      renderer.dispose();
      host.textContent = "3D viewer requires WebGL.";
      return;
    }
    renderer.setPixelRatio(1);
    renderer.setSize(width, height);
    renderer.localClippingEnabled = true;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    host.replaceChildren(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(ASSEMBLY_BACKGROUND);
    scene.add(new THREE.AmbientLight(0xffffff, 0.72));
    const key = new THREE.DirectionalLight(0xffffff, 0.7);
    key.position.set(80, 60, 120);
    scene.add(key);

    const pitch = pitchMm ?? 1;
    const built = buildAssemblyScene({
      parts,
      map: pitchMm === null ? [] : map,
      pitchMm: pitch,
      tab,
    });
    scene.add(built.root);
    const gridSize = Math.max(built.bounds.radius * 2.4, built.bounds.zMax, pitch * 4);
    const grid = new THREE.GridHelper(gridSize, 12, 0x8c97a4, 0xb7c0cb);
    grid.rotation.x = Math.PI / 2;
    scene.add(grid);
    renderer.clippingPlanes = built.clippingPlanes;

    const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 200000);
    camera.up.set(0, 0, 1);
    const target = new THREE.Vector3(0, 0, (built.bounds.zMin + built.bounds.zMax) / 2);
    applyPreset(
      camera,
      target,
      built.bounds.radius,
      built.bounds.zMin,
      built.bounds.zMax,
      preset
    );

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(target);
    controls.enableDamping = false;
    controls.update();

    const renderFrame = () => {
      renderer.render(scene, camera);
    };
    renderFrame();
    controls.addEventListener("change", renderFrame);

    const observer =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver((entries) => {
            const entry = entries[0];
            if (!entry) {
              return;
            }
            const nextW = Math.max(Math.floor(entry.contentRect.width), 1);
            const nextH = Math.max(Math.floor(entry.contentRect.height), 1);
            camera.aspect = nextW / nextH;
            applyPreset(
              camera,
              target,
              built.bounds.radius,
              built.bounds.zMin,
              built.bounds.zMax,
              preset
            );
            controls.target.copy(target);
            controls.update();
            renderer.setSize(nextW, nextH);
            renderFrame();
          })
        : null;
    observer?.observe(host);

    return () => {
      observer?.disconnect();
      controls.removeEventListener("change", renderFrame);
      controls.dispose();
      disposeAssemblyScene(built.root);
      grid.geometry.dispose();
      const gridMaterial = grid.material;
      if (Array.isArray(gridMaterial)) {
        gridMaterial.forEach((item) => item.dispose());
      } else {
        gridMaterial.dispose();
      }
      renderer.dispose();
      host.replaceChildren();
    };
  }, [parts, map, pitchMm, tab, preset, fitSerial]);

  return (
    <div
      ref={hostRef}
      className="rs-assembly-viewer-host"
      data-testid="assembly-viewer"
      data-view-tab={tab}
      data-view-preset={preset}
    />
  );
};
