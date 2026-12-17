/** Tailwind is used for layout/spacing utilities; brand colour comes from CSS variables (light/dark aware). */
module.exports = {
  safelist: ["score-high", "score-medium", "score-low", "score-unscored", "b-ok", "b-info", "b-warn", "b-danger", "b-neutral", "b-fact", "b-inference", "b-hypothesis"],
  content: ["../accounts/templatetags/*.py", "../insights/*.py", "../templates/**/*.html", "../static/js/**/*.js", "../*/templates/**/*.html"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        navy: { 950: "#060D1F", 900: "#0A1530", 800: "#101F45", 700: "#182A52" },
        royal: { 400: "#4C8DFF", 500: "#1D6BFF", 600: "#1457F5", 700: "#0F45C9" },
        sky: { 300: "#7DD3FC", 400: "#38BDF8", 500: "#0EA5E9" },
        ink: "var(--text)", mute: "var(--text-2)", faint: "var(--text-3)",
      },
      fontFamily: { display: ["Sora", "ui-sans-serif", "system-ui", "sans-serif"], body: ["Geist", "ui-sans-serif", "system-ui", "sans-serif"] },
      borderRadius: { xl2: "1.25rem" },
    },
  },
  plugins: [],
};
