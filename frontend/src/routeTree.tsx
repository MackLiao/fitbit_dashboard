import {
  createRootRoute,
  createRoute,
  Outlet,
} from "@tanstack/react-router";
import { Header } from "@/components/layout/Header";
import { Sidebar } from "@/components/layout/Sidebar";
import { ProtectedRoute } from "@/components/layout/ProtectedRoute";
import { LoginPage } from "@/pages/LoginPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { AdminDashboardPage } from "@/pages/AdminDashboardPage";
import { DeviceSetupPage } from "@/pages/DeviceSetupPage";
import { FitbitAuthPage } from "@/pages/FitbitAuthPage";

const rootRoute = createRootRoute({
  component: () => (
    <>
      <Header />
      <Outlet />
    </>
  ),
});

// Auth layout (no sidebar)
const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

// Redirect root to dashboard
const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: () => {
    window.location.href = "/dashboard";
    return null;
  },
});

// App layout (with sidebar)
const appLayoutRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: "app",
  component: () => (
    <div className="flex min-h-[calc(100vh-4rem)]">
      <Sidebar />
      <main className="flex-1 p-6">
        <Outlet />
      </main>
    </div>
  ),
});

const dashboardRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/dashboard",
  component: () => (
    <ProtectedRoute>
      <DashboardPage />
    </ProtectedRoute>
  ),
});

const deviceSetupRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/device-setup",
  component: () => (
    <ProtectedRoute>
      <DeviceSetupPage />
    </ProtectedRoute>
  ),
});

const adminRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/admin",
  component: () => (
    <ProtectedRoute requireAdmin>
      <AdminDashboardPage />
    </ProtectedRoute>
  ),
});

const fitbitAuthRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/fitbit-auth",
  component: () => (
    <ProtectedRoute>
      <FitbitAuthPage />
    </ProtectedRoute>
  ),
});

export const routeTree = rootRoute.addChildren([
  indexRoute,
  loginRoute,
  appLayoutRoute.addChildren([
    dashboardRoute,
    deviceSetupRoute,
    adminRoute,
    fitbitAuthRoute,
  ]),
]);
