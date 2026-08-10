import { Link, Outlet, useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { useDeliveryLocation } from "../context/LocationContext";

export function Layout() {
  const { itemCount } = useCart();
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();

  return (
    <div className="min-h-screen flex flex-col bg-light-grey">
      <header className="sticky top-0 z-20 bg-white border-b border-navy/10">
        <div className="mx-auto max-w-2xl flex items-center justify-between px-page py-3">
          <Link to="/restaurants" className="font-extrabold text-lg tracking-tight text-navy">
            CUB Eats
          </Link>

          <button
            onClick={() => navigate("/")}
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

          <Link
            id="cart-icon"
            to="/cart"
            className="relative flex items-center justify-center h-10 w-10 rounded-full hover:bg-navy/5"
            aria-label="Cart"
          >
            <CartIcon />
            {itemCount > 0 && (
              <span className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-navy text-white text-[11px] leading-[18px] text-center font-semibold">
                {itemCount}
              </span>
            )}
          </Link>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-2xl">
        <Outlet />
      </main>
    </div>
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
