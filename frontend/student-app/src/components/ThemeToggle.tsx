import { useTheme } from "../context/ThemeContext";
import { IconMoon, IconSun } from "./icons";

export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  return (
    <button
      onClick={toggleTheme}
      aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      className="pressable flex items-center justify-center h-11 w-11 rounded-full text-ink [@media(hover:hover)]:hover:bg-ink/5"
    >
      <span key={theme} className="animate-pop">
        {theme === "dark" ? <IconSun size={20} /> : <IconMoon size={20} />}
      </span>
    </button>
  );
}
