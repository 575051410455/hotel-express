import { Outlet, createRootRouteWithContext } from "@tanstack/react-router";
import type { QueryClient } from "@tanstack/react-query";
import { Toaster } from "sonner";

export interface RouterContext {
  queryClient: QueryClient;
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: () => (
    <div className="flex min-h-screen flex-col items-center justify-center gap-2">
      <p className="text-3xl font-semibold">404</p>
      <p className="text-sm text-muted-foreground">ไม่พบหน้าที่ต้องการ</p>
    </div>
  ),
});

function RootLayout() {
  return (
    <div dir="ltr" className="min-h-screen bg-background text-foreground">
      <Outlet />
      <Toaster richColors position="top-center" />
    </div>
  );
}
