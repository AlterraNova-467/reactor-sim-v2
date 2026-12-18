import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";

export interface ViewportHostProps {
  ready: boolean;
}

export const ViewportHost: React.FC<ViewportHostProps> = ({ ready }) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [rendererStatus, setRendererStatus] = useState<string>("Waiting for startup");

  useEffect(() => {
    if (!ready) {
      return;
    }

    const container = containerRef.current;
    if (!container) {
      return;
    }

    let renderer: THREE.WebGLRenderer | null = null;
    let frameId: number | null = null;
    let resizeObserver: ResizeObserver | null = null;

    try {
      const width = Math.max(container.clientWidth, 1);
      const height = Math.max(container.clientHeight, 1);

      const scene = new THREE.Scene();
      scene.background = new THREE.Color(0x020617);

      const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
      camera.position.set(4, 3, 4);
      camera.lookAt(0, 0, 0);

      // Neutral engineering reference grid and world axes (no placeholder geometry)
      const grid = new THREE.GridHelper(10, 10, 0x334155, 0x1e293b);
      scene.add(grid);

      const axes = new THREE.AxesHelper(1.5);
      scene.add(axes);

      renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(width, height);
      container.innerHTML = "";
      container.appendChild(renderer.domElement);

      const renderFrame = () => {
        if (!renderer) {
          return;
        }
        renderer.render(scene, camera);
      };

      renderFrame();
      setRendererStatus("Three.js WebGL viewport active (no design loaded)");

      if (typeof ResizeObserver !== "undefined") {
        resizeObserver = new ResizeObserver((entries) => {
          const entry = entries[0];
          if (!entry || !renderer) {
            return;
          }
          const nextWidth = Math.max(Math.floor(entry.contentRect.width), 1);
          const nextHeight = Math.max(Math.floor(entry.contentRect.height), 1);
          camera.aspect = nextWidth / nextHeight;
          camera.updateProjectionMatrix();
          renderer.setSize(nextWidth, nextHeight);
          frameId = window.requestAnimationFrame(renderFrame);
        });
        resizeObserver.observe(container);
      }

      return () => {
        if (frameId !== null) {
          window.cancelAnimationFrame(frameId);
        }
        resizeObserver?.disconnect();
        grid.geometry.dispose();
        axes.geometry.dispose();
        renderer?.dispose();
        if (container) {
          container.innerHTML = "";
        }
      };
    } catch {
      setRendererStatus("WebGL context unavailable in this environment");
      return undefined;
    }
  }, [ready]);

  return (
    <div className="relative flex h-full w-full flex-col bg-slate-950">
      <div
        ref={containerRef}
        data-testid="viewport-canvas-host"
        className="h-full w-full"
      />
      <div className="pointer-events-none absolute bottom-3 left-3 rounded border border-slate-800 bg-slate-900/90 px-2.5 py-1 font-mono text-[11px] text-slate-400">
        {rendererStatus}
      </div>
    </div>
  );
};
