import { Link } from "@tanstack/react-router";
import { Bot, ClipboardList, LayoutDashboard, ScrollText, Settings, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { NavUser } from "@/components/nav-user";
import type { CurrentUser } from "@/lib/api";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/dashboard", label: "ภาพรวม", icon: LayoutDashboard },
  { to: "/dashboard/tasks", label: "งานคีย์เอกสาร", icon: ClipboardList },
  { to: "/dashboard/workers", label: "RPA Worker", icon: Bot },
  { to: "/dashboard/audit-logs", label: "บันทึกการใช้งาน", icon: ScrollText, adminOnly: true },
  { to: "/dashboard/users", label: "ผู้ใช้งาน", icon: Users, adminOnly: true },
  { to: "/dashboard/settings", label: "ตั้งค่า", icon: Settings },
];

export function AppSidebar({ user }: { user: CurrentUser }) {
  const items = NAV_ITEMS.filter((item) => !item.adminOnly || user.role === "admin");

  return (
    <aside className="hidden w-60 shrink-0 flex-col border-l border-border bg-card md:flex">
      <div className="flex h-14 items-center gap-2 border-b border-border px-4">
        <div className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
          <Bot className="size-4" />
        </div>
        <div className="leading-tight">
          <p className="text-sm font-semibold">Express Auto-Key</p>
          <p className="text-[11px] text-muted-foreground">RPA Control</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-2">
        {items.map((item) => (
          <Link
            key={item.to}
            to={item.to}
            activeOptions={{ exact: item.to === "/dashboard" }}
            className={cn(
              "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground",
            )}
            activeProps={{ className: "bg-accent font-medium text-accent-foreground" }}
          >
            <item.icon className="size-4" />
            {item.label}
          </Link>
        ))}
      </nav>

      <div className="border-t border-border p-2">
        <NavUser user={user} />
      </div>
    </aside>
  );
}
