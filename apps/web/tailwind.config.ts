import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f0fdfa",
          100: "#ccfbf1",
          200: "#99f6e4",
          500: "#14b8a6",
          600: "#0d9488",
          700: "#0F766E",
          800: "#115E59",
          900: "#134e4a",
        },
        tp: {
          bg: "#F7F8FA",
          surface: "#FFFFFF",
          subtle: "#F1F5F9",
          ink: "#101828",
          muted: "#475467",
          border: "#E2E8F0",
          sidebar: "#101828",
          sidebarHover: "#1D2939",
          success: "#15803D",
          warning: "#B45309",
          danger: "#B91C1C",
          info: "#1D4ED8",
          reserved: "#7C3AED",
        },
        surface: {
          base: "#F7F8FA",
          card: "#FFFFFF",
          border: "#E2E8F0",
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
        subtle: "0 1px 2px 0 rgb(16 24 40 / 0.05)",
        panel: "0 4px 12px -2px rgb(16 24 40 / 0.08), 0 1px 3px 0 rgb(16 24 40 / 0.04)",
        popover: "0 12px 28px -4px rgb(16 24 40 / 0.14), 0 2px 6px -1px rgb(16 24 40 / 0.06)",
      },
    },
  },
  plugins: [],
};

export default config;
