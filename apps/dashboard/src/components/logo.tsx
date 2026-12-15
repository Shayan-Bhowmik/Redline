export function Logo() {
  return (
    <span className="flex items-center gap-2.5 font-display text-[22px] font-medium tracking-[-0.4px]">
      <span aria-hidden className="relative size-[26px] rounded-[8px] bg-foreground">
        <span className="absolute inset-x-[5px] top-[11.5px] h-[3px] -rotate-[14deg] rounded-full bg-brand" />
      </span>
      Redline
    </span>
  );
}
