import { useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import type { MenuItem } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { RushHourAlertPanel } from "../components/RushHourAlertPanel";
import { MenuItemForm } from "../components/MenuItemForm";
import { MenuItemRow } from "../components/MenuItemRow";
import { Card } from "../components/ui";

// Restaurant self-service management — deliberately scoped to this one
// restaurant's own data (see CLAUDE.md's Current build scope: the
// founder-facing cross-restaurant admin panel stays deferred; this
// un-defers just the restaurant's-own-data slice of it). Deals/Offers
// (CLAUDE.md's Rush hour alerts + Deals/Offers section, Stage 2) has a
// clear structural home to slot into here next, as its own Card section
// alongside Rush hour alert — not built yet, deliberately.
export function ManageScreen() {
  const { auth } = useAuth();

  // --- Open/closed toggle — relocated verbatim from QueueScreen's header,
  // same fetch/handler logic, same behavior. ---
  const [isActive, setIsActive] = useState<boolean | null>(null);
  const [togglingActive, setTogglingActive] = useState(false);

  useEffect(() => {
    if (!auth) return;
    api.whoAmI(auth.token).then((me) => setIsActive(me.is_active)).catch(() => {});
  }, [auth]);

  const toggleActive = async () => {
    if (!auth || isActive === null || togglingActive) return;
    const next = !isActive;
    setTogglingActive(true);
    try {
      const result = await api.setActive(auth.token, next);
      setIsActive(result.is_active);
    } catch {
      // leave isActive unchanged — the toggle just visually snaps back
    } finally {
      setTogglingActive(false);
    }
  };

  // --- Menu items ---
  const [items, setItems] = useState<MenuItem[]>([]);
  const [itemsError, setItemsError] = useState<string | null>(null);
  const [showAddForm, setShowAddForm] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .listMenuItems(auth.token)
      .then(setItems)
      .catch((err) => setItemsError(err instanceof ApiError ? err.detail : "Couldn't load menu items."));
  }, [auth]);

  if (!auth) return null;

  const handleCreated = (item: MenuItem) => {
    setItems((prev) => [...prev, item].sort((a, b) => a.name.localeCompare(b.name)));
    setShowAddForm(false);
  };

  const handleUpdated = (item: MenuItem) => {
    setItems((prev) => prev.map((i) => (i.id === item.id ? item : i)));
    setEditingId(null);
  };

  const handleRemoved = (id: number) => {
    setItems((prev) => prev.filter((i) => i.id !== id));
  };

  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-label text-navy/50 mb-2">Status</h2>
        {/* Same open/closed control as before — grey/green, not red,
            since closing is routine here, not destructive. */}
        {isActive !== null && (
          <button
            onClick={toggleActive}
            disabled={togglingActive}
            className={`flex items-center gap-2 rounded-full pl-1 pr-3 py-1 text-sm font-medium border transition-colors duration-150 disabled:opacity-50 ${
              isActive ? "border-healthy-green/30 text-healthy-green" : "border-navy/20 text-navy/50"
            }`}
          >
            <span
              className={`flex h-6 w-11 items-center rounded-full p-0.5 transition-colors duration-150 ${isActive ? "bg-healthy-green" : "bg-navy/20"}`}
            >
              <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform duration-150 ${isActive ? "translate-x-5" : "translate-x-0"}`} />
            </span>
            {isActive ? "Open" : "Closed"}
          </button>
        )}
      </Card>

      <RushHourAlertPanel token={auth.token} />

      {/* Deals/Offers slots in here next (CLAUDE.md Stage 2) — not built
          yet. */}

      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-label text-navy/50">Menu items</h2>
          {!showAddForm && (
            <button onClick={() => setShowAddForm(true)} className="text-sm font-medium text-mobility-blue">
              + Add item
            </button>
          )}
        </div>

        {itemsError && <p className="text-sm text-diversity-red mb-3">{itemsError}</p>}

        {showAddForm && (
          <MenuItemForm token={auth.token} onSaved={handleCreated} onCancel={() => setShowAddForm(false)} />
        )}

        {items.length === 0 && !itemsError && !showAddForm && (
          <p className="text-sm text-navy/40 py-6 text-center">No menu items yet.</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) =>
            editingId === item.id ? (
              <MenuItemForm key={item.id} token={auth.token} item={item} onSaved={handleUpdated} onCancel={() => setEditingId(null)} />
            ) : (
              <MenuItemRow
                key={item.id}
                token={auth.token}
                item={item}
                onEdit={() => setEditingId(item.id)}
                onUpdated={handleUpdated}
                onRemoved={handleRemoved}
              />
            ),
          )}
        </div>
      </Card>
    </div>
  );
}
