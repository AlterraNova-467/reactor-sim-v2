import React, { useCallback } from "react";
import { PadlockIcon } from "./PadlockIcon";
import { playClickTick, playHoverTick } from "../audio/uiAudio";

export interface ButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "disabled"> {
  gated?: boolean;
  gatedReason?: string;
  latched?: boolean;
  icon?: React.ReactNode;
}

export const Button: React.FC<ButtonProps> = ({
  gated = false,
  gatedReason,
  latched = false,
  icon,
  className,
  children,
  onClick,
  onPointerEnter,
  type = "button",
  title,
  ...rest
}) => {
  const classes = ["rs-button"];
  if (gated) {
    classes.push("is-gated");
  }
  if (latched) {
    classes.push("is-latched");
  }
  if (className) {
    classes.push(className);
  }

  const handlePointerEnter = useCallback(
    (event: React.PointerEvent<HTMLButtonElement>) => {
      if (!gated) {
        playHoverTick();
      }
      onPointerEnter?.(event);
    },
    [gated, onPointerEnter]
  );

  const handleClick = useCallback(
    (event: React.MouseEvent<HTMLButtonElement>) => {
      if (gated) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      playClickTick();
      onClick?.(event);
    },
    [gated, onClick]
  );

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLButtonElement>) => {
      if (gated && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        event.stopPropagation();
      }
      rest.onKeyDown?.(event);
    },
    [gated, rest]
  );

  const accessibleTitle = gated && gatedReason ? gatedReason : title;

  return (
    <button
      {...rest}
      type={type}
      className={classes.join(" ")}
      aria-disabled={gated ? true : undefined}
      aria-pressed={latched ? true : undefined}
      title={accessibleTitle}
      data-gated={gated ? "true" : "false"}
      data-latched={latched ? "true" : "false"}
      onPointerEnter={handlePointerEnter}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      {icon ? <span className="rs-button-icon">{icon}</span> : null}
      <span className="rs-button-label">{children}</span>
      {gated ? <PadlockIcon className="rs-button-padlock" /> : null}
    </button>
  );
};
