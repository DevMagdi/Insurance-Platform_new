/**
 * The route guard is the second half of a permission rule, and it was the half that broke: the API granted
 * an account-manager seat `leads.view_assigned` and served its lead, while `App.tsx` still admitted only
 * `leads.view_own` / `leads.view_all` — so the seat got a bare 403 with no navigation. Found by assigning a
 * lead to that seat and signing in as it (the exact flow the office asked for).
 *
 * These tests render the real router with a permission set, so a guard that drifts from the matrix fails
 * here instead of in front of a client.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import App from "@/App";
import { ar } from "@/lib/i18n/ar";

const BOARD = {
  columns: [
    {
      status: "contacted",
      count: 1,
      items: [
        {
          id: "lead-1",
          name: "مجموعة الشرق للمقاولات",
          type: "company",
          status: "contacted",
          mobile: "+201000000003",
          contact_name: "نهى كامل",
          headcount: 40,
          next_followup_at: null,
          followup_overdue: false,
          insurance_type: "تأمين طبي",
          insurer: null,
          assignee_name: "حسام مدير الحسابات",
        },
      ],
    },
  ],
};

const ROUTES: Record<string, unknown> = {
  "/leads/board": BOARD,
  "/leads/stats": {
    my_leads: 1,
    new_week: 0,
    meetings_week: 0,
    meetings_today: 0,
    followups_overdue: 0,
    converted_month: 0,
    conversion_rate_pct: 0,
  },
  "/lost-reasons": [],
  "/requests": { items: [], total: 0, page: 1, page_size: 10 },
};

vi.mock("@/lib/api/client", () => {
  const call = (path: string) => {
    const key = Object.keys(ROUTES).find((route) => path.startsWith(route));
    return Promise.resolve(key ? ROUTES[key] : {});
  };
  class ApiError extends Error {
    status = 400;
  }
  return {
    api: {
      get: (path: string) => call(path),
      post: () => Promise.resolve({}),
      patch: () => Promise.resolve({}),
      put: () => Promise.resolve({}),
      upload: () => Promise.resolve({}),
    },
    ApiError_: ApiError,
    duplicateInfo: () => ({ leadId: null, name: null, hidden: false, message: "duplicate" }),
    onUnauthorized: () => () => undefined,
  };
});

const AUTH: { user: Record<string, unknown> | null } = { user: null };

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({
    user: AUTH.user,
    isManager: false,
    isPortal: false,
    can: (slug: string) => Boolean((AUTH.user?.permissions as string[] | undefined)?.includes(slug)),
    canAny: (...slugs: string[]) => slugs.some((slug) => Boolean((AUTH.user?.permissions as string[] | undefined)?.includes(slug))),
    ready: true,
    logout: vi.fn(),
  }),
}));

vi.mock("@/components/Toast", () => ({
  useToast: () => vi.fn(),
  ToastProvider: ({ children }: { children: React.ReactNode }) => children,
}));

function harness(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: 0, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("route guards follow the permission matrix", () => {
  it("lets a non-rep seat holding only leads.view_assigned open its board", async () => {
    AUTH.user = {
      full_name: "حسام مدير الحسابات",
      role: "account_manager",
      scope_mode: "all",
      permissions: ["requests.view", "leads.view_assigned", "clients.view_all"],
    };
    harness("/leads");
    expect(await screen.findByText("مجموعة الشرق للمقاولات")).toBeInTheDocument();
    expect(screen.queryByText(ar.common.forbiddenTitle)).not.toBeInTheDocument();
  });

  it("still refuses a seat with no lead permission, and offers a way back", async () => {
    AUTH.user = {
      full_name: "منى خدمة العملاء",
      role: "customer_service",
      scope_mode: "all",
      permissions: ["requests.view", "requests.manage"],
    };
    harness("/leads");
    expect(await screen.findByText(ar.common.forbiddenTitle)).toBeInTheDocument();
    // the refusal used to be a bare card: no header, no sidebar, no link out
    expect(screen.getByRole("link", { name: ar.common.backToDashboard })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: ar.nav.ariaLabel })).toBeInTheDocument();
  });
});
