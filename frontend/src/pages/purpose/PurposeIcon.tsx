import React from "react";

export const PurposeIcon: React.FC<{
  svg: string;
  className?: string;
  title: string;
}> = ({ svg, className, title }) => {
  return (
    <span
      className={className ?? "rs-purpose-icon"}
      role="img"
      aria-label={title}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
};
