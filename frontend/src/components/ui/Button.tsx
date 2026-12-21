import React from "react";
import { Loader2 } from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "dark";
export type ButtonSize = "xs" | "sm" | "md";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  active?: boolean;
  loading?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-sky-600 text-white border border-sky-600 hover:bg-sky-700 hover:border-sky-700 shadow-xs",
  secondary:
    "bg-white text-slate-700 border border-slate-200 hover:bg-slate-50 hover:border-slate-300 shadow-2xs",
  ghost:
    "bg-transparent text-slate-600 border border-transparent hover:bg-slate-100 hover:text-slate-900",
  danger:
    "bg-white text-rose-600 border border-rose-200 hover:bg-rose-50 hover:border-rose-300",
  dark:
    "bg-slate-800/80 text-slate-200 border border-slate-700/80 hover:bg-slate-700 hover:text-white",
};

const ACTIVE_CLASSES: Record<ButtonVariant, string> = {
  primary: "bg-sky-700 border-sky-700 ring-2 ring-sky-200",
  secondary: "bg-sky-50 text-sky-700 border-sky-300 hover:bg-sky-50",
  ghost: "bg-sky-50 text-sky-700 hover:bg-sky-100",
  danger: "bg-rose-50 border-rose-300",
  dark: "bg-sky-500/20 text-sky-300 border-sky-400/60 hover:bg-sky-500/25 hover:text-sky-200",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  xs: "px-2 py-1 text-[11px] gap-1 rounded-md",
  sm: "px-2.5 py-1.5 text-xs gap-1.5 rounded-lg",
  md: "px-3.5 py-2 text-sm gap-1.5 rounded-lg",
};

export function Button({
  variant = "secondary",
  size = "sm",
  active = false,
  loading = false,
  className = "",
  disabled,
  children,
  type = "button",
  ...rest
}: ButtonProps) {
  const variantCls = active ? `${VARIANT_CLASSES[variant]} ${ACTIVE_CLASSES[variant]}` : VARIANT_CLASSES[variant];
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40 disabled:opacity-50 ${SIZE_CLASSES[size]} ${variantCls} ${className}`}
      {...rest}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />}
      {children}
    </button>
  );
}
