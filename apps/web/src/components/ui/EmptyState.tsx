import React from "react";

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-card border border-dashed border-tp-border bg-tp-subtle/50 px-4 py-8 text-center">
      {icon && (
        <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-white text-tp-muted shadow-subtle">
          {icon}
        </div>
      )}
      <p className="text-sm font-semibold text-tp-ink">{title}</p>
      {description && <p className="mt-1 max-w-xs text-xs text-tp-muted">{description}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}
