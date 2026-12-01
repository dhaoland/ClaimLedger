import { cva, type VariantProps } from 'class-variance-authority'
import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-medium transition-[background-color,border-color,color,box-shadow] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:pointer-events-none disabled:opacity-45 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground shadow-[0_1px_0_rgb(0_0_0/0.08),inset_0_1px_0_rgb(255_255_255/0.12)] hover:bg-primary/90',
        outline: 'border border-border bg-surface text-foreground shadow-[0_1px_0_rgb(0_0_0/0.03)] hover:border-border-strong hover:bg-muted',
        ghost: 'text-foreground-2 hover:bg-muted hover:text-foreground',
        danger: 'border border-border bg-surface text-danger hover:border-danger/40 hover:bg-danger-soft',
      },
      size: {
        default: 'h-9 px-3.5 text-[0.84rem]',
        sm: 'h-7.5 px-2.5 text-[0.78rem]',
      },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
)

export function Button({ className, variant, size, ...props }: ComponentProps<'button'> & VariantProps<typeof buttonVariants>) {
  return <button type="button" data-slot="button" className={cn(buttonVariants({ variant, size }), className)} {...props} />
}
