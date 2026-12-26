"use client";

import React, { useId, useState } from "react";

export function AccessibleTooltip({
  content,
  children,
}: {
  content: string;
  children: React.ReactNode;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);

  return (
    <span
      className="relative inline-flex"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      <span aria-describedby={open ? id : undefined}>{children}</span>
      {open && (
        <span
          id={id}
          role="tooltip"
          className="pointer-events-none absolute bottom-full left-1/2 z-40 mb-1.5 -translate-x-1/2 whitespace-nowrap rounded-md bg-tp-sidebar px-2 py-1 text-[11px] font-medium text-white shadow-popover"
        >
          {content}
        </span>
      )}
    </span>
  );
}
