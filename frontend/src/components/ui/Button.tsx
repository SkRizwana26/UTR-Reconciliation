import React from 'react';
import { cn } from '@/utils/format';

type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
type ButtonSize = 'sm' | 'md' | 'lg';

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    'bg-blue-700 text-white hover:bg-blue-800 border border-blue-700 focus-visible:ring-blue-600 disabled:bg-blue-300 disabled:border-blue-300',
  secondary:
    'bg-navy-900 text-white hover:bg-navy-800 border border-navy-900 focus-visible:ring-navy-700 disabled:bg-slate-400 disabled:border-slate-400',
  outline:
    'bg-white text-slate-700 hover:bg-slate-50 border border-slate-300 focus-visible:ring-blue-600 disabled:text-slate-400',
  ghost:
    'bg-transparent text-slate-700 hover:bg-slate-100 border border-transparent focus-visible:ring-blue-600 disabled:text-slate-400',
  danger:
    'bg-red-600 text-white hover:bg-red-700 border border-red-600 focus-visible:ring-red-600 disabled:bg-red-300',
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-xs gap-1.5',
  md: 'h-9 px-4 text-sm gap-2',
  lg: 'h-10 px-5 text-sm gap-2',
};

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export function Button({
  variant = 'primary',
  size = 'md',
  className,
  type = 'button',
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        'inline-flex items-center justify-center rounded-md font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 disabled:cursor-not-allowed',
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className
      )}
      {...props}
    />
  );
}
