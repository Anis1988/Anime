/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        studio: {
          canvas: "#0E1116",
          surface: "#151A22",
          elevated: "#1C2330",
          border: "#273041",
          ink: "#F3F0E8",
          muted: "#9AA4B5",
          vermilion: "#E84A3C",
          cobalt: "#3B82F6",
        },
      },
      fontFamily: {
        display: ['"Space Grotesk"', "system-ui", "sans-serif"],
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
