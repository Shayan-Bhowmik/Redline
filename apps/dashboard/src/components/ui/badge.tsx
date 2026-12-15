import { mergeProps } from "@base-ui/react/merge-props"
import { useRender } from "@base-ui/react/use-render"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"

const badgeVariants = cva(
  "group/badge inline-flex h-5 w-fit shrink-0 items-center justify-center gap-1 overflow-hidden rounded-full border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap [&>svg]:pointer-events-none [&>svg]:size-3!",
  {
    variants: {
      variant: {
        // Frosted pill above the hero headline.
        glass: "glass h-[42px] gap-2.5 rounded-pill px-4 text-body text-foreground",
        // Small pill above section titles.
        eyebrow: "h-9 gap-2 rounded-pill border-border bg-surface-2 px-3.5 text-sm text-foreground",
        // Severity chips: outlined in the severity color, always with a text label.
        critical: "border-current text-sev-critical",
        high: "border-current text-sev-high",
        medium: "border-current text-sev-medium",
        low: "border-current text-sev-low",
        ok: "border-current text-ok",
      },
    },
    defaultVariants: {
      variant: "eyebrow",
    },
  }
)

function Badge({
  className,
  variant = "eyebrow",
  render,
  ...props
}: useRender.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return useRender({
    defaultTagName: "span",
    props: mergeProps<"span">(
      {
        className: cn(badgeVariants({ variant }), className),
      },
      props
    ),
    render,
    state: {
      slot: "badge",
      variant,
    },
  })
}

export { Badge, badgeVariants }
