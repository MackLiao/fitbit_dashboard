import { useState } from "react";
import { useAuth } from "@/hooks/useAuth";
import { useAuthStore } from "@/stores/authStore";
import api from "@/api/client";
import { toast } from "sonner";

export function DeviceSetupPage() {
  const { user } = useAuth();
  const fetchProfile = useAuthStore((s) => s.fetchProfile);
  const [deviceId, setDeviceId] = useState(user?.device_id ?? "");
  const [loading, setLoading] = useState(false);

  const handleSetDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      await api.post("/users/device", { device_id: deviceId });
      toast.success("Device ID set successfully.");
      fetchProfile();
    } catch (err: unknown) {
      toast.error("Failed to set device ID.");
    } finally {
      setLoading(false);
    }
  };

  const handleAuthorizeFitbit = async () => {
    try {
      const { data } = await api.get("/fitbit/authorize");
      window.location.href = data.auth_url;
    } catch {
      toast.error("Failed to get Fitbit authorization URL.");
    }
  };

  const handleTerminate = async () => {
    if (!confirm("Are you sure you want to terminate this trial?")) return;
    try {
      await api.post("/users/terminate");
      toast.success("Trial terminated.");
      fetchProfile();
    } catch {
      toast.error("Failed to terminate trial.");
    }
  };

  if (!user) return null;

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <h1 className="text-2xl font-bold">Device Setup</h1>

      <div className="rounded-md border border-border bg-card p-6">
        <h2 className="mb-4 text-lg font-semibold">Research Device ID</h2>
        <form onSubmit={handleSetDevice} className="flex gap-2">
          <input
            type="text"
            value={deviceId}
            onChange={(e) => setDeviceId(e.target.value)}
            placeholder="e.g. device001"
            required
            className="flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={loading}
            className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {loading ? "..." : "Save"}
          </button>
        </form>
      </div>

      <div className="rounded-md border border-border bg-card p-6">
        <h2 className="mb-4 text-lg font-semibold">Fitbit Account</h2>
        {user.has_fitbit ? (
          <p className="text-sm text-green-600">Fitbit account linked.</p>
        ) : (
          <button
            onClick={handleAuthorizeFitbit}
            className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            Authorize Fitbit Account
          </button>
        )}
      </div>

      {user.device_id && (
        <div className="rounded-md border border-destructive/20 bg-card p-6">
          <h2 className="mb-4 text-lg font-semibold text-destructive">
            Terminate Trial
          </h2>
          <p className="mb-4 text-sm text-muted-foreground">
            This will end the current trial and archive all data.
          </p>
          <button
            onClick={handleTerminate}
            className="rounded-md bg-destructive px-4 py-2 text-sm font-medium text-destructive-foreground hover:bg-destructive/90"
          >
            Terminate Trial
          </button>
        </div>
      )}
    </div>
  );
}
