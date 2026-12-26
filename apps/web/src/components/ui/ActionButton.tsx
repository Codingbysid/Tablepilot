import React from "react";
import { Loader2 } from "lucide-react";

type Variant = "primary" | "secondary" | "danger" | "warning" | "ghost";
type Size = "sm" | "md" | "touch";

const VARIANT_CLASSES: Record<Variant, string> = {
  primary:
    "bg-brand-700 text-white hover:bg-brand-800 border border-brand-700 shadow-subtle",
  secondary:
    "bg-white text-tp-ink border border-tp-border hover:bg-tp-subtle",
  danger:
    "bg-red-700 text-white hover:bg-red-800 border border-red-700 shadow-subtle",
  warning:
    "bg-amber-700 text-white hover:bg-amber-800 border border-amber-700 shadow-subtle",
  ghost:
    "bg-transparent text-tp-muted border border-transparent hover:bg-tp-subtle hover:text-tp-ink",
};

const SIZE_CLASSES: Record<Size, string> = {
  sm: "min-h-[34px] px-3 py-1.5 text-xs",
  md: "min-h-[40px] px-3.5 py-2 text-xs font-semibold",
  touch: "min-h-[44px] px-4 py-2.5 text-sm font-semibold",
};

export interface ActionButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  icon?: React.ReactNode;
}

export function ActionButton({
  variant = "secondary",
  size = "md",
  loading = false,
  icon,
  disabled,
  className = "",
  children,
  type = "button",
  ...rest
}: ActionButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...rest}
    >
      {loading ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
      ) : (
        icon
      )}
      {children}
    </button>
  );
}
