import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f0fdf4",
          100: "#dcfce7",
          600: "#15803d",
          700: "#166534",
          800: "#14532d",
        },
        surface: {
          base: "#fafaf9",
          card: "#ffffff",
          border: "#e7e5e4",
        },
      },
    },
  },
  plugins: [],
};

export default config;
