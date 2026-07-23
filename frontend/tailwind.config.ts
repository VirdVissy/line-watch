import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          DEFAULT: "#0b0d12",
          soft: "#11141b",
          softer: "#151a24",
          muted: "#1a1f2b"
        },
        accent: {
          DEFAULT: "#7cf2c1",
          warm: "#ffb259",
          hot: "#ff5e7e"
        }
      },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"]
      },
      boxShadow: {
        glass:
          "0 2px 6px rgba(0,0,0,0.3), 0 8px 24px rgba(0,0,0,0.4), inset 0 1px 0 rgba(255,255,255,0.04)",
        panel:
          "0 4px 12px rgba(0,0,0,0.35), 0 20px 48px rgba(0,0,0,0.55), inset 0 1px 0 rgba(255,255,255,0.05)",
        "accent-glow": "0 0 0 1px rgba(124,242,193,0.25), 0 8px 24px rgba(124,242,193,0.15)"
      },
      keyframes: {
        "fade-in": {
          from: { opacity: "0", transform: "translateY(4px)" },
          to: { opacity: "1", transform: "translateY(0)" }
        },
        pulse: {
          "0%, 100%": { opacity: "1", transform: "scale(1)" },
          "50%": { opacity: "0.6", transform: "scale(0.92)" }
        }
      },
      animation: {
        "fade-in": "fade-in 200ms ease-out",
        "pulse-slow": "pulse 2.4s ease-in-out infinite"
      }
    }
  },
  plugins: []
};

export default config;
