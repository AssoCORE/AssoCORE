"use client";

import { type ReactNode, useEffect } from "react";

import { useAuth } from "@/components/auth/AuthProvider";

import { AppSidebar } from "@/components/custom/sidebar";
import { TopBar } from "@/components/custom/topbar";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { Toaster } from "@/components/ui/sonner";
import { useNotificationToasts } from "@/hooks/use-notification-toasts";
import { setRealtimeTopics } from "@/lib/realtime";
import type { NotificationOut } from "@/lib/types";

export function AppShell({
  children,
  associationName,
  unreadMessages,
  notifications,
  unreadCount,
}: {
  children: ReactNode;
  associationName: string;
  unreadMessages: number;
  notifications: NotificationOut[];
  unreadCount: number;
}) {
  const me = useAuth();
  // The feed's posts reach `feed:all` and one topic per audience role; admins
  // get every restricted post on `feed:admin`.
  const roleKey = me.roles.map((r) => r.name).join(",");
  useEffect(() => {
    const roles = roleKey.split(",").filter(Boolean);
    setRealtimeTopics("feed", ["feed:all", ...roles.map((r) => `feed:${r}`)]);
  }, [roleKey]);
  useNotificationToasts();
  return (
    <SidebarProvider
      // Collapsed, the sidebar keeps room for the logo and its margins.
      style={{ "--sidebar-width-icon": "4rem" } as React.CSSProperties}
    >
      {/* Keyboard users skip the sidebar and top bar; visible only on focus. */}
      <a
        href="#contenu"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:text-sm focus:shadow-md focus:ring-2 focus:ring-ring"
      >
        Aller au contenu
      </a>
      <AppSidebar
        associationName={associationName}
        unreadMessages={unreadMessages}
      />
      {/* SidebarInset is already the <main> landmark: the page area is a div. */}
      <SidebarInset className="flex min-h-svh flex-col bg-background">
        <TopBar
          associationName={associationName}
          notifications={notifications}
          unreadCount={unreadCount}
        />
        <div
          id="contenu"
          tabIndex={-1}
          className="flex flex-1 flex-col p-3 outline-none sm:p-4 md:p-6"
        >
          {children}
        </div>
      </SidebarInset>
      <Toaster position="bottom-right" closeButton />
    </SidebarProvider>
  );
}
