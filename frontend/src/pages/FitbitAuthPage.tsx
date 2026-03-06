import { useEffect, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import api from "@/api/client";
import { toast } from "sonner";

export function FitbitAuthPage() {
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const navigate = useNavigate();

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");

    if (!code) {
      setStatus("error");
      toast.error("No authorization code received.");
      return;
    }

    api
      .get(`/fitbit/callback?code=${code}`)
      .then(() => {
        setStatus("success");
        toast.success("Fitbit account linked successfully!");
        setTimeout(() => navigate({ to: "/dashboard" }), 1500);
      })
      .catch(() => {
        setStatus("error");
        toast.error("Failed to link Fitbit account.");
      });
  }, [navigate]);

  return (
    <div className="flex min-h-[50vh] items-center justify-center">
      <div className="text-center">
        {status === "loading" && <p>Linking Fitbit account...</p>}
        {status === "success" && (
          <p className="text-green-600">
            Fitbit account linked! Redirecting...
          </p>
        )}
        {status === "error" && (
          <p className="text-destructive">
            Failed to link Fitbit account.{" "}
            <a href="/device-setup" className="text-primary hover:underline">
              Try again
            </a>
          </p>
        )}
      </div>
    </div>
  );
}
