import { Command } from "cmdk";
import { useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import { Bot, ClipboardList, LayoutDashboard, ScrollText, Settings, Users } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

const COMMANDS = [
  { to: "/dashboard", label: "ภาพรวม", icon: LayoutDashboard },
  { to: "/dashboard/tasks", label: "งานคีย์เอกสาร", icon: ClipboardList },
  { to: "/dashboard/workers", label: "RPA Worker", icon: Bot },
  { to: "/dashboard/audit-logs", label: "บันทึกการใช้งาน", icon: ScrollText },
  { to: "/dashboard/users", label: "ผู้ใช้งาน", icon: Users },
  { to: "/dashboard/settings", label: "ตั้งค่า", icon: Settings },
] as const;

interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CommandPalette({ open, onOpenChange }: CommandPaletteProps) {
  const navigate = useNavigate();

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        onOpenChange(!open);
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onOpenChange]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="p-0">
        <DialogTitle className="sr-only">ค้นหาคำสั่ง</DialogTitle>
        <DialogDescription className="sr-only">พิมพ์เพื่อค้นหาหน้าในระบบ</DialogDescription>
        <Command label="คำสั่ง" className="overflow-hidden rounded-lg">
          <Command.Input
            placeholder="ไปที่หน้า…"
            className="w-full border-b border-border bg-transparent px-4 py-3 text-sm outline-none"
          />
          <Command.List className="max-h-72 overflow-y-auto p-2">
            <Command.Empty className="px-3 py-6 text-center text-sm text-muted-foreground">
              ไม่พบคำสั่งที่ตรงกัน
            </Command.Empty>
            {COMMANDS.map((item) => (
              <Command.Item
                key={item.to}
                value={item.label}
                onSelect={() => {
                  onOpenChange(false);
                  void navigate({ to: item.to });
                }}
                className="flex cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-sm data-[selected=true]:bg-accent"
              >
                <item.icon className="size-4" />
                {item.label}
              </Command.Item>
            ))}
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
