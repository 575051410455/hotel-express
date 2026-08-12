import { Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-provider";

interface SiteHeaderProps {
  title: string;
  description?: string;
  onOpenCommand: () => void;
  actions?: React.ReactNode;
}

export function SiteHeader({ title, description, onOpenCommand, actions }: SiteHeaderProps) {
  return (
    <header className="flex h-14 items-center gap-3 border-b border-border bg-card/60 px-4 backdrop-blur">
      <div className="min-w-0 flex-1">
        <h1 className="truncate text-sm font-semibold">{title}</h1>
        {description ? <p className="truncate text-xs text-muted-foreground">{description}</p> : null}
      </div>
      {actions}
      <Button variant="outline" size="sm" onClick={onOpenCommand} className="gap-2">
        <Search className="size-3.5" />
        <span className="hidden sm:inline">ค้นหา</span>
        <kbd className="hidden rounded border border-border px-1 text-[10px] sm:inline">Ctrl K</kbd>
      </Button>
      <ThemeToggle />
    </header>
  );
}
