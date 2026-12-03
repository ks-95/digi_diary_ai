/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        serif: ["Georgia", "Cambria", "Times New Roman", "serif"],
        mono: ["JetBrains Mono", "Consolas", "monospace"],
      },
      colors: {
        navy: {
          950: "#080E1D",
          900: "#0F172A",
          800: "#1E293B",
          700: "#334155",
        },
      },
    },
  },
  plugins: [],
};
