import React from "react";

export type BadgeVariant = "success" | "info" | "warning" | "danger" | "neutral" | "cache";

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  dot?: boolean;
  pulse?: boolean;
}

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  success: "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/20",
  info: "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/20",
  warning: "bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-600/25",
  danger: "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/20",
  neutral: "bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/15",
  cache: "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-500/35",
};

const DOT_CLASSES: Record<BadgeVariant, string> = {
  success: "bg-emerald-500",
  info: "bg-sky-500",
  warning: "bg-amber-500",
  danger: "bg-rose-500",
  neutral: "bg-slate-400",
  cache: "bg-emerald-500",
};

export function Badge({
  variant = "neutral",
  dot = false,
  pulse = false,
  className = "",
  children,
  ...rest
}: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${BADGE_CLASSES[variant]} ${className}`}
      {...rest}
    >
      {dot && (
        <span className="relative flex h-1.5 w-1.5 shrink-0">
          {pulse && (
            <span
              className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-75 ${DOT_CLASSES[variant]}`}
            />
          )}
          <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${DOT_CLASSES[variant]}`} />
        </span>
      )}
      {children}
    </span>
  );
}
