import { cn } from "@/lib/utils";

type SwitchProps = Omit<React.ComponentProps<"button">, "onChange" | "role"> & {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
};

/** An on/off switch: a button with role="switch", so Space and Enter toggle it. The hit area
 * reaches 44 px around the 24 px track. */
export function Switch({ checked, onCheckedChange, className, ...props }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border border-border transition-colors duration-200 before:absolute before:-inset-2.5 disabled:cursor-not-allowed disabled:opacity-50",
        checked ? "bg-foreground" : "bg-surface-2",
        className,
      )}
      {...props}
    >
      <span
        aria-hidden
        className={cn(
          "size-4 rounded-full transition-transform duration-200 motion-reduce:transition-none",
          checked ? "translate-x-[22px] bg-background" : "translate-x-[3px] bg-muted-foreground",
        )}
      />
    </button>
  );
}
