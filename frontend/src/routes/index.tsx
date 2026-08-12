import { createFileRoute, redirect } from "@tanstack/react-router";
import { currentUserQueryOptions } from "@/lib/api";

export const Route = createFileRoute("/")({
  beforeLoad: async ({ context }) => {
    const user = await context.queryClient.ensureQueryData(currentUserQueryOptions);
    throw redirect({ to: user ? "/dashboard" : "/login" });
  },
});
