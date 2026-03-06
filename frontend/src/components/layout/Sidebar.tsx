import { Link, useRouterState } from "@tanstack/react-router";
import { useAuth } from "@/hooks/useAuth";

const navItems = [
  { to: "/dashboard" as const, label: "Dashboard" },
  { to: "/device-setup" as const, label: "Device Setup" },
];

const adminItems = [
  { to: "/admin" as const, label: "User Management" },
];

export function Sidebar() {
  const { user } = useAuth();
  const { location } = useRouterState();

  return (
    <aside className="w-56 border-r border-border bg-card p-4">
      <nav className="space-y-1">
        {navItems.map((item) => (
          <Link
            key={item.to}
            to={item.to}
            className={`block rounded-md px-3 py-2 text-sm ${
              location.pathname === item.to
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-secondary"
            }`}
          >
            {item.label}
          </Link>
        ))}
        {user?.admin &&
          adminItems.map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className={`block rounded-md px-3 py-2 text-sm ${
                location.pathname === item.to
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-secondary"
              }`}
            >
              {item.label}
            </Link>
          ))}
      </nav>
    </aside>
  );
}
