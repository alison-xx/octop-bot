import { afterEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseSectionMode,
  legacySection,
  tabCapability,
  visibleSections,
  visibleTabs,
} from "./settingsModel";

const admin = { role: "admin", permissions: [] };

afterEach(() => vi.unstubAllEnvs());

describe("settings centre model", () => {
  it("shows every tab to an admin, but no ACP to a cloud tenant", () => {
    expect(visibleTabs("tools", { user: admin, cloudTenant: false })).toEqual([
      "builtin",
      "skills",
      "skill-packages",
      "plugins",
      "acp",
      "secrets",
    ]);
    // A cloud tenant never sees the host's ACP runners or environment variables.
    expect(visibleTabs("tools", { user: admin, cloudTenant: true })).toEqual([
      "builtin",
      "skills",
      "skill-packages",
      "plugins",
    ]);
  });

  it("drops sections whose tabs the account may not open", () => {
    const member = { role: "user", permissions: ["memory"] };
    const sections = visibleSections({ user: member, cloudTenant: false });
    expect(sections).toContain("knowledge");
    expect(sections).toContain("connect"); // the phone tab needs no permission
    expect(sections).not.toContain("tools");
    expect(
      visibleTabs("knowledge", { user: member, cloudTenant: false }),
    ).toEqual(["memory"]);
  });

  it("shows the enterprise section only where plans are offered", () => {
    const member = { role: "user", permissions: [] };
    expect(visibleSections({ user: member, cloudTenant: true })).not.toContain(
      "enterprise",
    );
    expect(
      visibleSections({
        user: member,
        cloudTenant: true,
        enterpriseOffer: true,
      }),
    ).toContain("enterprise");
  });

  it("leaves knowledge bases out for cloud tenants", () => {
    const admin = { role: "admin", permissions: [] };
    expect(
      visibleTabs("knowledge", { user: admin, cloudTenant: true }),
    ).toEqual(["memory"]);
    expect(
      visibleTabs("knowledge", { user: admin, cloudTenant: false }),
    ).toContain("knowledge");
  });

  it("shows enterprise management only on an enterprise instance, to org admins", () => {
    const orgAdmin = { role: "org_admin", permissions: ["org.members"] };
    const member = { role: "user", permissions: ["memory"] };
    expect(
      visibleSections({ user: orgAdmin, cloudTenant: true, enterprise: true }),
    ).toContain("enterprise");
    expect(
      visibleSections({ user: orgAdmin, cloudTenant: true, enterprise: false }),
    ).not.toContain("enterprise");
    expect(
      visibleSections({ user: member, cloudTenant: true, enterprise: true }),
    ).not.toContain("enterprise");
    expect(visibleSections({ user: admin, cloudTenant: false })).not.toContain(
      "enterprise",
    );
  });

  it("prefers management over the plan offer on an enterprise instance", () => {
    const orgAdmin = { role: "org_admin", permissions: ["org.members"] };
    const member = { role: "user", permissions: [] };
    const both = { cloudTenant: true, enterprise: true, enterpriseOffer: true };
    expect(enterpriseSectionMode({ user: orgAdmin, ...both })).toBe("manage");
    expect(enterpriseSectionMode({ user: member, ...both })).toBe("offer");
    expect(
      enterpriseSectionMode({
        user: member,
        cloudTenant: true,
        enterprise: true,
      }),
    ).toBeNull();
  });

  it("maps the old settings tabs and capability tabs", () => {
    expect(legacySection("notifications")).toBe("general");
    expect(legacySection("privacy")).toBe("general");
    expect(legacySection("models")).toBe("models");
    expect(legacySection("bogus")).toBeNull();
    expect(tabCapability("tasks")).toBe("tasks");
    expect(tabCapability("phone")).toBeNull();
  });

  it("hides Octop Bot server features in the Octop theme build", () => {
    vi.stubEnv("VITE_OCTOP_THEME", "1");
    const sections = visibleSections({ user: admin, cloudTenant: false });
    expect(sections).not.toContain("usage");
    expect(sections).not.toContain("voice");
    expect(visibleTabs("connect", { user: admin, cloudTenant: false })).toEqual(
      ["connectors", "channels"],
    );
  });
});
