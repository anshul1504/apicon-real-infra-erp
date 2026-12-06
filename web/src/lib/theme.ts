import type { ThemeConfig } from "antd";

// Palette from apicon.in (--theme-color, --title-color, --body-color, --yellow-color) + Apicon logo green
export const brand = {
  primary: "#465AA3",
  primaryHover: "#3A4D8F",
  primarySoft: "#EEF1F9",
  ink: "#0E121D",
  dark: "#080E1C",
  body: "#4D5765",
  gray: "#888C97",
  accent: "#FFB539",
  secondary: "#367A3F",
  danger: "#DC3545",
  surface: "#F3F4F6",
  border: "#E9EDF5",
};

export const theme: ThemeConfig = {
  token: {
    colorPrimary: brand.primary,
    colorInfo: brand.primary,
    colorSuccess: brand.secondary,
    colorWarning: "#E39B12",
    colorError: brand.danger,
    colorLink: brand.primary,
    colorText: brand.ink,
    colorTextSecondary: brand.body,
    colorTextTertiary: brand.gray,
    colorBorder: "#DDE2EC",
    colorBorderSecondary: brand.border,
    colorBgLayout: brand.surface,
    fontFamily: "Poppins, system-ui, sans-serif",
    fontSize: 14,
    borderRadius: 8,
    borderRadiusLG: 12,
    controlHeight: 38,
    controlHeightLG: 46,
    boxShadowTertiary: "0 1px 2px rgba(14,18,29,.04)",
  },
  components: {
    Layout: { siderBg: brand.ink, headerBg: "#ffffff", bodyBg: brand.surface },
    Menu: { darkItemBg: brand.ink, darkSubMenuItemBg: brand.ink, darkItemSelectedBg: "rgba(70,90,163,.35)",
      itemBorderRadius: 8, itemMarginInline: 10, itemHeight: 40, iconSize: 16, darkGroupTitleColor: "#6E7487" },
    Button: { fontWeight: 500, primaryShadow: "0 4px 12px rgba(70,90,163,.25)", defaultShadow: "none" },
    Card: { headerFontSize: 15, paddingLG: 20 },
    Table: { headerBg: "#F8F9FB", rowHoverBg: "#F5F7FC", headerSplitColor: "transparent", cellPaddingBlock: 14 },
    Input: { activeShadow: "0 0 0 3px rgba(70,90,163,.12)" },
    Select: { optionSelectedBg: brand.primarySoft },
    Breadcrumb: { itemColor: brand.gray, lastItemColor: brand.body, linkColor: brand.gray },
    Tag: { defaultBg: "#F1F3F8" },
  },
};

export const statusColor: Record<string, string> = {
  draft: "default",
  in_review: "processing",
  returned: "warning",
  approved: "success",
  rejected: "error",
  cancelled: "default",
  closed: "default",
  active: "success",
  blocked: "error",
};
