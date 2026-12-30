import React from "react";
import { Loader2 } from "lucide-react";

type Variant = "primary" | "secondary" | "danger" | "warning" | "ghost";
type Size = "sm" | "md" | "touch";

const VARIANT_CLASSES: Record<Variant, string> = {
  primary:
    "bg-[#a3ff52] text-[#090c10] hover:bg-[#b6ff75] border border-[#a3ff52] font-semibold shadow-subtle",
  secondary:
    "bg-[#141b24] text-slate-100 border border-white/15 hover:bg-[#1a2330] hover:border-white/25",
  danger:
    "bg-rose-600 text-white hover:bg-rose-500 border border-rose-500/80 shadow-subtle",
  warning:
    "bg-amber-500 text-[#090c10] hover:bg-amber-400 border border-amber-400 font-semibold shadow-subtle",
  ghost:
    "bg-transparent text-slate-300 border border-transparent hover:bg-white/[0.06] hover:text-white",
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
