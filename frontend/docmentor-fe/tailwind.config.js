/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        background: "#09090b",
        surface: "#101014",
        "surface-elevated": "#18181f",
        accent: "#6366f1",
        primary: "#818cf8",
        secondary: "#38bdf8",
        "text-main": "#f4f4f5",
        "text-muted": "#a1a1aa",
        "border-color": "rgba(255, 255, 255, 0.08)",

        /* Restored & harmonized semantic tokens used across components */
        apple: {
          bg: "#09090b",
          surface: "#121217",
          "surface-secondary": "#1c1c24",
          primary: "#f4f4f5",
          "primary-muted": "#a1a1aa",
          "text-main": "#f4f4f5",
          "text-secondary": "#a1a1aa",
          accent: "#818cf8",
          border: "rgba(255, 255, 255, 0.08)",
        },
      },
      animation: {
        "fade-in": "fadeIn 0.5s ease-out",
        "slide-in-left": "slideInLeft 0.5s ease-out",
        "slide-in-right": "slideInRight 0.5s ease-out",
        "scale-up": "scaleUp 0.35s ease-out",
        "bounce-slow": "bounce 2s infinite",
        float: "float 4s ease-in-out infinite",
        gradient: "gradient 3s linear infinite",
      },
      keyframes: {
        fadeIn: {
          "0%": { opacity: "0", transform: "translateY(12px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        slideInLeft: {
          "0%": { opacity: "0", transform: "translateX(-32px)" },
          "100%": { opacity: "1", transform: "translateX(0)" },
        },
        slideInRight: {
          "0%": { opacity: "0", transform: "translateX(32px)" },
          "100%": { opacity: "1", transform: "translateX(0)" },
        },
        scaleUp: {
          "0%": { opacity: "0", transform: "scale(0.92)" },
          "100%": { opacity: "1", transform: "scale(1)" },
        },
        float: {
          "0%": { transform: "translateY(0px)" },
          "50%": { transform: "translateY(-8px)" },
          "100%": { transform: "translateY(0px)" },
        },
        gradient: {
          "0%, 100%": { backgroundPosition: "0% 50%" },
          "50%": { backgroundPosition: "100% 50%" },
        },
      },
      backgroundSize: {
        "gradient-animate": "200% auto",
      },
    },
  },
  plugins: [],
};
