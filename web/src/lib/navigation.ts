import {
  Bookmark,
  GitBranch,
  History,
  LayoutDashboard,
  Settings,
  Table2,
  TerminalSquare,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  readonly id: string;
  readonly label: string;
  readonly href: string;
  readonly icon: LucideIcon;
  readonly description: string;
  readonly badge?: string;
}

export interface NavGroup {
  readonly id: string;
  readonly label: string;
  readonly items: readonly NavItem[];
}

export const NAV_GROUPS: readonly NavGroup[] = [
  {
    id: "workspace",
    label: "Workspace",
    items: [
      {
        id: "overview",
        label: "Overview",
        href: "/",
        icon: LayoutDashboard,
        description: "Workspace home and onboarding checklist",
      },
      {
        id: "query",
        label: "Query Workspace",
        href: "/query",
        icon: TerminalSquare,
        description: "Natural-language-to-SQL query workspace",
      },
      {
        id: "history",
        label: "Query History",
        href: "/history",
        icon: History,
        description: "Review, search, and manage persisted query history",
      },
      {
        id: "saved",
        label: "Saved Queries",
        href: "/saved",
        icon: Bookmark,
        description: "Reusable natural-language query templates",
      },
    ],
  },
  {
    id: "data",
    label: "Data",
    items: [
      {
        id: "schema",
        label: "Database Schema",
        href: "/schema",
        icon: GitBranch,
        description: "Read-only schema explorer (Stage 5)",
      },
      {
        id: "tables",
        label: "Tables",
        href: "/tables",
        icon: Table2,
        description: "Table directory and column metadata (Stage 5)",
      },
    ],
  },
  {
    id: "account",
    label: "Account",
    items: [
      {
        id: "settings",
        label: "Settings",
        href: "/settings",
        icon: Settings,
        description: "Appearance preferences and workspace details",
      },
    ],
  },
] as const;

export const ALL_NAV_ITEMS: readonly NavItem[] = NAV_GROUPS.flatMap(
  (group) => group.items,
);

export function getNavItemByPathname(pathname: string): NavItem {
  const exact = ALL_NAV_ITEMS.find((item) => item.href === pathname);
  if (exact) {
    return exact;
  }
  const nested = ALL_NAV_ITEMS.find(
    (item) => item.href !== "/" && pathname.startsWith(`${item.href}/`),
  );
  return nested ?? ALL_NAV_ITEMS[0]!;
}
