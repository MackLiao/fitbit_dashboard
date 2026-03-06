import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import api from "@/api/client";
import { UserTable } from "@/components/dashboard/UserTable";
import { useWebSocket } from "@/hooks/useWebSocket";
import type { UserListItem } from "@/types";
import { toast } from "sonner";

export function AdminDashboardPage() {
  const queryClient = useQueryClient();
  const { statuses, connected } = useWebSocket();

  const { data: users = [], isLoading } = useQuery<UserListItem[]>({
    queryKey: ["admin-users"],
    queryFn: async () => {
      const { data } = await api.get("/admin/users");
      return data;
    },
    refetchInterval: 60_000,
  });

  const terminateMutation = useMutation({
    mutationFn: async (username: string) => {
      await api.post(`/admin/users/${username}/terminate`);
    },
    onSuccess: (_data, username) => {
      toast.success(`Trial terminated for ${username}.`);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: () => {
      toast.error("Failed to terminate trial.");
    },
  });

  const handleTerminate = (username: string) => {
    if (confirm(`Are you sure you want to terminate the trial for ${username}?`)) {
      terminateMutation.mutate(username);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Admin Dashboard</h1>
        <div className="flex items-center gap-2">
          <span
            className={`inline-block h-2 w-2 rounded-full ${connected ? "bg-green-500" : "bg-red-500"}`}
          />
          <span className="text-xs text-muted-foreground">
            {connected ? "Live" : "Disconnected"}
          </span>
        </div>
      </div>

      {isLoading ? (
        <p className="text-muted-foreground">Loading users...</p>
      ) : (
        <UserTable data={users} onTerminate={handleTerminate} />
      )}

      {statuses.length > 0 && (
        <div className="rounded-md border border-border bg-card p-6">
          <h2 className="mb-4 text-lg font-semibold">Live Device Status</h2>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {statuses.map((s) => (
              <div
                key={s.username}
                className={`rounded-md border p-3 text-sm ${
                  s.low_battery || s.no_sync
                    ? "border-destructive/30 bg-destructive/5"
                    : "border-border"
                }`}
              >
                <div className="font-medium">{s.username}</div>
                <div className="text-muted-foreground">
                  {s.device_version} - {s.battery} ({s.battery_level}%)
                </div>
                {s.low_battery && <span className="text-xs text-destructive">Low battery</span>}
                {s.no_sync && <span className="ml-2 text-xs text-destructive">No sync</span>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
