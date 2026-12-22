"use client";

import {
  Calendar,
  ChevronDown,
  CreditCard,
  FileText,
  Folder,
  ImageIcon,
  LayoutGrid,
  LogOut,
  MailOpen,
  MessagesSquare,
  Newspaper,
  Package,
  Receipt,
  Search,
  Settings,
  ShieldCheck,
  User as UserIcon,
  Users,
  Vote,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ComponentType, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { SearchPalette } from "@/components/custom/search-palette";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { useLogout } from "@/hooks/use-logout";
import { useRealtime } from "@/hooks/use-realtime";
import { unreadMessagesTotal } from "@/lib/actions/messages";
import {
  EXPENSE_SUBMITTERS,
  FINANCE_ROLES,
  isAdmin as hasAdminRole,
  hasRole,
  labelOf,
  NEWSLETTER_SENDERS,
  NEWSLETTER_WRITERS,
} from "@/lib/roles";
import { cn } from "@/lib/utils";

type NavItem = {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  /** Shown only to holders of one of these roles. UX only, like the rest. */
  roles?: readonly string[];
  /** Unread count shown next to the label. */
  badge?: number;
  /** Sub-paths that belong to another item, so only that one is highlighted. */
  exclude?: string[];
};

const publicItems: NavItem[] = [
  { label: "Accueil", href: "/", icon: LayoutGrid },
  { label: "Évènements", href: "/event", icon: Calendar },
  { label: "Messages", href: "/messages", icon: MessagesSquare },
  { label: "Dossiers", href: "/file", icon: FileText },
  { label: "Sondages", href: "/poll", icon: Vote },
  { label: "Inventaire", href: "/inventory", icon: Package },
  { label: "Profil", href: "/profile", icon: UserIcon },
];

const adminItems: NavItem[] = [
  { label: "Gestion des adhérents", href: "/adminUser", icon: Users },
  { label: "Stockage", href: "/adminStorage", icon: Folder },
  { label: "Paramètres", href: "/settings", icon: Settings },
];

// Treasurer or admin (#271); F11, F12 and F10 add their pages here.
const financeItems: NavItem[] = [
  { label: "Budget", href: "/budget", icon: Wallet, roles: EXPENSE_SUBMITTERS },
  {
    label: "Paiements",
    href: "/payments",
    icon: CreditCard,
    roles: FINANCE_ROLES,
  },
  {
    label: "Documents",
    href: "/documents",
    icon: Receipt,
    roles: FINANCE_ROLES,
  },
];

// Grows with F5 (newsletters), F8 (polls) and the other communication tools.
const communicationItems: NavItem[] = [
  {
    label: "Newsletter",
    href: "/newsletter",
    icon: Newspaper,
    roles: NEWSLETTER_WRITERS,
    exclude: ["/newsletter/subscribers"],
  },
  {
    label: "Abonnés newsletter",
    href: "/newsletter/subscribers",
    icon: MailOpen,
    roles: NEWSLETTER_SENDERS,
  },
];

export function AppSidebar({
  associationName,
  unreadMessages,
}: {
  associationName: string;
  /** Server-rendered count; message events refresh it. */
  unreadMessages: number;
}) {
  const { state } = useSidebar();
  const user = useAuth();
  const logout = useLogout();
  // UX only — the backend's require_admin enforces it on every admin call.
  const isAdmin = hasAdminRole(user);
  const collapsed = state === "collapsed";
  const [searchOpen, setSearchOpen] = useState(false);
  const visible = (items: NavItem[]) =>
    items.filter((i) => !i.roles || hasRole(user, ...i.roles));
  const commItems = visible(communicationItems);
  const finItems = visible(financeItems);
  // A fresh server count (after a navigation) replaces the live one.
  const [unread, setUnread] = useState(unreadMessages);
  const [served, setServed] = useState(unreadMessages);
  if (served !== unreadMessages) {
    setServed(unreadMessages);
    setUnread(unreadMessages);
  }
  const recount = () => void unreadMessagesTotal().then(setUnread);
  useRealtime(["message", "conversation"], recount, recount);
  const mainItems = publicItems.map((i) =>
    i.href === "/messages" ? { ...i, badge: unread } : i
  );

  return (
    <Sidebar collapsible="icon" className="border-r-0">
      <SidebarHeader className="gap-3 p-3">
        {/* One line each, clipped while the sidebar widens: wrapping during
            the animation made the header taller for a moment. */}
        <div className="flex items-center gap-2 overflow-hidden whitespace-nowrap">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-white/10">
            <ImageIcon className="size-5 text-white/80" />
          </div>
          {!collapsed && (
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-sm font-semibold text-sidebar-foreground">
                {associationName}
              </span>
              <span className="flex min-w-0 items-center gap-1 text-xs text-sidebar-foreground/60">
                <UserIcon className="size-3 shrink-0" />
                <span className="truncate">
                  {user.roles.map(labelOf).join(", ") || "Aucun rôle"}
                </span>
              </span>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={() => setSearchOpen(true)}
          aria-label={collapsed ? "Rechercher (Ctrl+/)" : undefined}
          className={cn(
            "flex h-9 items-center gap-2 overflow-hidden whitespace-nowrap rounded-md border border-white/10 bg-white/5 text-left text-sm text-sidebar-foreground/60 transition hover:bg-white/10",
            collapsed ? "mx-auto w-10 justify-center" : "px-2.5"
          )}
        >
          <Search className="size-4 shrink-0" />
          {!collapsed && (
            <>
              <span className="flex-1">Recherche</span>
              <kbd className="rounded border border-white/10 px-1 text-[10px]">
                Ctrl+/
              </kbd>
            </>
          )}
        </button>
        <SearchPalette
          open={searchOpen}
          onOpenChange={setSearchOpen}
          pages={[
            ...mainItems,
            ...commItems,
            ...finItems,
            ...(isAdmin ? adminItems : []),
          ]}
        />
      </SidebarHeader>

      <div className="relative">
        <SidebarTrigger
          className={cn(
            "absolute -right-3 top-1 z-20 size-6 rounded-full border border-white/10 bg-white text-slate-800 shadow hover:bg-white"
          )}
        />
      </div>

      <SidebarContent className="gap-1 px-2 group-data-[collapsible=icon]:px-4">
        <NavSection title="Public" items={mainItems} collapsed={collapsed} />
        {commItems.length > 0 && (
          <NavSection
            title="Communication"
            items={commItems}
            collapsed={collapsed}
          />
        )}
        {finItems.length > 0 && (
          <NavSection title="Finance" items={finItems} collapsed={collapsed} />
        )}
        {isAdmin && (
          <NavSection title="Admin" items={adminItems} collapsed={collapsed} />
        )}
      </SidebarContent>

      <SidebarFooter className="gap-3 p-3 group-data-[collapsible=icon]:px-4">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              tooltip="Confidentialité"
              className="text-sidebar-foreground/70 hover:bg-white/5"
            >
              <Link href="/confidentialite">
                <ShieldCheck />
                {!collapsed && <span>Confidentialité</span>}
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              tooltip="Se déconnecter"
              // brand-red reads at 4.3:1 on the navy sidebar; red-400 at 5.7:1.
              className="text-red-400 hover:bg-white/5 hover:text-red-400"
            >
              <button
                type="button"
                aria-label="Se déconnecter"
                onClick={() => void logout()}
              >
                <LogOut />
                {!collapsed && <span>Se déconnecter</span>}
              </button>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
    </Sidebar>
  );
}

function NavSection({
  title,
  items,
  collapsed,
}: {
  title: string;
  items: NavItem[];
  collapsed: boolean;
}) {
  const pathname = usePathname();

  // Collapsed, a rule takes the title's place at its height, so the icons stay
  // where their rows were.
  if (collapsed) {
    return (
      <SidebarGroup className="p-0">
        <div className="flex h-8 items-center px-1" aria-hidden>
          <span className="h-px w-full bg-white/10" />
        </div>
        <SidebarMenu>
          {items.map((item) => (
            <NavItemRow key={item.href} item={item} pathname={pathname} />
          ))}
        </SidebarMenu>
      </SidebarGroup>
    );
  }

  return (
    <Collapsible defaultOpen className="group/section">
      <SidebarGroup className="p-0">
        <CollapsibleTrigger asChild>
          <button
            type="button"
            className="flex h-8 w-full items-center justify-between whitespace-nowrap rounded-md px-3 text-xs font-medium uppercase tracking-wide text-sidebar-foreground/60 transition hover:text-sidebar-foreground"
          >
            {title}
            <ChevronDown className="size-3 transition-transform group-data-[state=closed]/section:-rotate-90" />
          </button>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <SidebarMenu>
            {items.map((item) => (
              <NavItemRow key={item.href} item={item} pathname={pathname} />
            ))}
          </SidebarMenu>
        </CollapsibleContent>
      </SidebarGroup>
    </Collapsible>
  );
}

function NavItemRow({ item, pathname }: { item: NavItem; pathname: string }) {
  // Sub-pages (/event/12, /adminUser/3) keep their section highlighted.
  const active =
    pathname === item.href ||
    (item.href !== "/" &&
      pathname.startsWith(`${item.href}/`) &&
      !item.exclude?.some((x) => pathname.startsWith(x)));
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        asChild
        isActive={active}
        tooltip={item.label}
        className={cn(
          "relative text-sidebar-foreground/80 hover:bg-white/5 hover:text-sidebar-foreground",
          active &&
            "bg-transparent text-sidebar-primary hover:bg-white/5 hover:text-sidebar-primary data-[active=true]:bg-transparent data-[active=true]:text-sidebar-primary"
        )}
      >
        <Link href={item.href}>
          <item.icon />
          <span>{item.label}</span>
          {active && (
            <span className="absolute inset-y-1 right-0 w-1 rounded-l bg-sidebar-primary" />
          )}
        </Link>
      </SidebarMenuButton>
      {item.badge ? (
        <SidebarMenuBadge className="rounded-full bg-sidebar-primary text-sidebar-primary-foreground peer-data-[active=true]/menu-button:text-sidebar-primary-foreground">
          {item.badge}
        </SidebarMenuBadge>
      ) : null}
    </SidebarMenuItem>
  );
}
