"use client";

import type { ReactNode } from "react";

import { AppSidebar } from "@/components/custom/sidebar";
import { TopBar } from "@/components/custom/topbar";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { Toaster } from "@/components/ui/sonner";
import { useNotificationToasts } from "@/hooks/use-notification-toasts";
import type { NotificationOut } from "@/lib/types";

export function AppShell({
  children,
  notifications,
  unreadCount,
}: {
  children: ReactNode;
  notifications: NotificationOut[];
  unreadCount: number;
}) {
  useNotificationToasts();
  return (
    <SidebarProvider>
      {/* Keyboard users skip the sidebar and top bar; visible only on focus. */}
      <a
        href="#contenu"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:text-sm focus:shadow-md focus:ring-2 focus:ring-ring"
      >
        Aller au contenu
      </a>
      <AppSidebar />
      {/* SidebarInset is already the <main> landmark: the page area is a div. */}
      <SidebarInset className="flex min-h-svh flex-col bg-background">
        <TopBar notifications={notifications} unreadCount={unreadCount} />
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
