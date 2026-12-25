import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link, NavLink, Outlet, matchPath, useLocation, useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { locationColor, locationLabel, useDeliveryLocation } from "../context/LocationContext";
import { ThemeToggle } from "./ThemeToggle";
import { IconBag, IconChevron, IconHome, IconPin, IconReceipt, IconUser } from "./icons";
import { haptic } from "../lib/haptics";

// Screens that show the bottom tab dock. Focused flows (checkout, drop-off
// picker, live tracking, group cart, share links) hide it so the one task
// on screen gets the whole viewport.
const DOCK_ROUTES = ["/restaurants", "/restaurants/:id", "/history", "/cart", "/profile", "/stats", "/settings"];

export function Layout() {
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const showDock = DOCK_ROUTES.some((pattern) => matchPath(pattern, pathname));
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 4);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // --dock-space: how much room fixed bottom bars and page content must
  // leave for the dock (+ the home indicator). Screens use it via
  // `pb-[var(--dock-space)]` / `bottom: calc(var(--dock-space) + …)`.
  const style = {
    "--dock-space": showDock ? "calc(5.25rem + env(safe-area-inset-bottom))" : "env(safe-area-inset-bottom)",
  } as CSSProperties;

  return (
    <div className="min-h-screen flex flex-col bg-paper" style={style}>
      <header
        className={`sticky top-0 z-30 bg-paper pt-[env(safe-area-inset-top)] transition-shadow duration-200 ${
          scrolled ? "shadow-[0_1px_0_color-mix(in_srgb,var(--color-ink)_8%,transparent)]" : ""
        }`}
      >
        <div className="mx-auto max-w-2xl flex items-center gap-2 px-page h-16">
          <Link to="/restaurants" dir="ltr" className="pressable flex items-baseline gap-0.5 min-h-11 py-3 text-ink shrink-0" aria-label="CUB Eats home">
            <span className="text-[1.375rem] font-black tracking-[-0.06em] leading-none">cub</span>
            <span className="h-2 w-2 rounded-full bg-signal translate-y-[-1px]" />
            <span className="text-[1.375rem] font-black tracking-[-0.06em] leading-none">eats</span>
          </Link>

          <button
            onClick={() => navigate("/drop-off")}
            className="pressable ms-auto flex items-center gap-2 min-h-10 max-w-[58%] rounded-full bg-surface px-3 text-sm font-medium text-ink shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--color-ink)_10%,transparent)]"
            aria-label={selected ? `Drop-off: ${locationLabel(selected)}. Change` : "Set drop-off"}
          >
            {selected ? (
              <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: locationColor(selected) }} />
            ) : (
              <IconPin size={16} className="shrink-0 text-ink/60" />
            )}
            <span className="truncate">{selected ? locationLabel(selected) : "Set drop-off"}</span>
            <IconChevron size={14} className="shrink-0 text-ink/40 rotate-90" />
          </button>

          <ThemeToggle />
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-2xl" style={{ paddingBottom: showDock ? "var(--dock-space)" : undefined }}>
        <Outlet />
      </main>

      {showDock && <TabDock />}
    </div>
  );
}

function TabDock() {
  const { itemCount } = useCart();
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 z-30 mx-auto max-w-[28rem] px-4"
      style={{ bottom: "max(0.75rem, env(safe-area-inset-bottom))" }}
    >
      <div className="flex items-stretch justify-between rounded-full bg-ticket p-1.5 shadow-lift">
        <Tab to="/restaurants" label="Eat" icon={<IconHome />} matchAlso={["/restaurants/:id"]} />
        <Tab to="/history" label="Orders" icon={<IconReceipt />} />
        <Tab to="/cart" label="Cart" id="cart-icon" icon={<CartGlyph count={itemCount} />} />
        <Tab to="/profile" label="You" icon={<IconUser />} matchAlso={["/stats", "/settings"]} />
      </div>
    </nav>
  );
}

function Tab({ to, label, icon, id, matchAlso = [] }: { to: string; label: string; icon: ReactNode; id?: string; matchAlso?: string[] }) {
  const { pathname } = useLocation();
  const extra = matchAlso.some((p) => matchPath(p, pathname));
  return (
    <NavLink
      to={to}
      id={id}
      onClick={() => haptic("select")}
      className={({ isActive }) => {
        const active = isActive || extra;
        return `pressable relative flex-1 flex flex-col items-center justify-center gap-0.5 min-h-14 rounded-full text-[0.6875rem] font-semibold transition-colors duration-200 ${
          active ? "bg-white/14 text-on-ticket" : "text-on-ticket/60 [@media(hover:hover)]:hover:text-on-ticket"
        }`;
      }}
    >
      {icon}
      <span>{label}</span>
    </NavLink>
  );
}

/** Bag icon + sticker-yellow count that pops whenever the count changes. */
function CartGlyph({ count }: { count: number }) {
  const prev = useRef(count);
  const [bump, setBump] = useState(0);
  useEffect(() => {
    if (count > prev.current) setBump((b) => b + 1);
    prev.current = count;
  }, [count]);
  return (
    <span className="relative">
      <IconBag />
      {count > 0 && (
        <span
          key={bump}
          className="absolute -top-1.5 -end-2.5 min-w-[1.25rem] h-5 px-1 rounded-full bg-sticker text-on-sticker text-[0.6875rem] leading-5 text-center font-bold tabular-nums animate-pop"
          aria-label={`${count} in cart`}
        >
          {count}
        </span>
      )}
    </span>
  );
}
