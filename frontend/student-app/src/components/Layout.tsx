import { Link, Outlet, useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { ThemeToggle } from "./ThemeToggle";

export function Layout() {
  const { itemCount } = useCart();
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();

  return (
    <div className="min-h-screen flex flex-col bg-light-grey">
      {/* pt-[env(safe-area-inset-top)] on the header itself (not the inner
          content div) so the bg-surface fill extends under the status
          bar/Dynamic Island in the Capacitor native shell instead of
          leaving a gap above the colored bar. Falls back to 0 in a browser
          tab, where the env() var is unset. */}
      <header className="sticky top-0 z-20 bg-surface border-b border-navy/10 pt-[env(safe-area-inset-top)]">
        <div className="mx-auto max-w-2xl flex items-center justify-between px-page py-3">
          <Link to="/restaurants" className="font-extrabold text-lg tracking-tight text-navy">
            CUB Eats
          </Link>

          <button
            onClick={() => navigate("/drop-off")}
            className="flex items-center gap-1.5 text-sm text-navy/60 hover:text-navy max-w-[45%] truncate"
          >
            {selected ? (
              <>
                <span
                  className="inline-block h-2.5 w-2.5 rounded-full shrink-0"
                  style={{ backgroundColor: selected.college.primary_color }}
                />
                <span className="truncate">
                  {selected.college.name}
                  {selected.dropPoint.block_label ? ` ${selected.dropPoint.block_label}` : ""}
                </span>
              </>
            ) : (
              <span>Set drop-off</span>
            )}
          </button>

          <div className="flex items-center gap-0.5 shrink-0">
            <ThemeToggle />

            <Link
              to="/profile"
              className="flex items-center justify-center h-10 w-10 rounded-full text-navy hover:bg-navy/5"
              aria-label="Your account"
            >
              <ProfileIcon />
            </Link>

            <Link
              to="/history"
              className="flex items-center justify-center h-10 w-10 rounded-full text-navy hover:bg-navy/5"
              aria-label="Order history"
            >
              <HistoryIcon />
            </Link>

            <Link
              id="cart-icon"
              to="/cart"
              className="relative flex items-center justify-center h-10 w-10 rounded-full text-navy hover:bg-navy/5"
              aria-label="Cart"
            >
              <CartIcon />
              {itemCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-navy-solid text-white text-[11px] leading-[18px] text-center font-semibold">
                  {itemCount}
                </span>
              )}
            </Link>
          </div>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-2xl">
        <Outlet />
      </main>
    </div>
  );
}

function ProfileIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="8" r="4" />
      <path d="M4 20c0-4.4 3.6-8 8-8s8 3.6 8 8" />
    </svg>
  );
}

function HistoryIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
      <path d="M3 3v5h5" />
      <path d="M12 7v5l4 2" />
    </svg>
  );
}

function CartIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="9" cy="21" r="1" />
      <circle cx="20" cy="21" r="1" />
      <path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6" />
    </svg>
  );
}
