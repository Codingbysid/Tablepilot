import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "rgba(163, 255, 82, 0.10)",
          100: "rgba(163, 255, 82, 0.18)",
          200: "rgba(163, 255, 82, 0.32)",
          500: "#A3FF52",
          600: "#A3FF52",
          700: "#A3FF52",
          800: "#B6FF75",
          900: "#090C10",
        },
        lime: {
          tp: "#A3FF52",
          tpHover: "#B6FF75",
        },
        tp: {
          bg: "#090C10",
          surface: "#0F141B",
          elevated: "#141B24",
          subtle: "#141B24",
          ink: "#F1F5F9",
          muted: "#94A3B8",
          border: "rgba(255, 255, 255, 0.08)",
          borderStrong: "rgba(255, 255, 255, 0.14)",
          sidebar: "#0F141B",
          sidebarHover: "#1A2330",
          success: "#34D399",
          warning: "#FBBF24",
          danger: "#FB7185",
          info: "#38BDF8",
          reserved: "#A78BFA",
        },
        surface: {
          base: "#090C10",
          card: "#0F141B",
          border: "rgba(255, 255, 255, 0.08)",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "Geist",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          '"Segoe UI"',
          "Roboto",
          "sans-serif",
        ],
      },
      borderRadius: {
        panel: "12px",
        card: "10px",
      },
      boxShadow: {
        subtle: "0 1px 2px 0 rgb(0 0 0 / 0.35)",
        panel: "0 6px 20px -4px rgb(0 0 0 / 0.55), 0 2px 6px -1px rgb(0 0 0 / 0.35)",
        popover: "0 16px 36px -6px rgb(0 0 0 / 0.72), 0 4px 10px -2px rgb(0 0 0 / 0.45)",
      },
    },
  },
  plugins: [],
};

export default config;
