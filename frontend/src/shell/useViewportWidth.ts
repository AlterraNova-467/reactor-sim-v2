import { useEffect, useState } from "react";
import { readViewportWidth } from "./responsive";

export function useViewportWidth(forcedWidth?: number): number {
  const [width, setWidth] = useState<number>(() =>
    forcedWidth ?? readViewportWidth()
  );

  useEffect(() => {
    if (typeof forcedWidth === "number") {
      setWidth(forcedWidth);
      return;
    }
    const onResize = () => setWidth(readViewportWidth());
    window.addEventListener("resize", onResize);
    onResize();
    return () => window.removeEventListener("resize", onResize);
  }, [forcedWidth]);

  return typeof forcedWidth === "number" ? forcedWidth : width;
}
