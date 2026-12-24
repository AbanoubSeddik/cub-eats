import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Bundle, Deal, Driver, DriverWithLink, MenuItem } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { MenuItemForm } from "../components/MenuItemForm";
import { MenuItemRow } from "../components/MenuItemRow";
import { BundleForm } from "../components/BundleForm";
import { BundleRow } from "../components/BundleRow";
import { DealForm } from "../components/DealForm";
import { DealRow } from "../components/DealRow";
import { DriverForm } from "../components/DriverForm";
import { DriverRow } from "../components/DriverRow";
import { ShareLinkCard } from "../components/ShareLinkCard";
import { DashboardLinkCard } from "../components/DashboardLinkCard";
import { OneTimeLinkCard } from "../components/OneTimeLinkCard";
import { DeliverySlotsSection } from "../components/DeliverySlotsSection";
import { Card } from "../components/ui";
import { AlertPhoneCard } from "../components/AlertPhoneCard";
import { PrepTimeCard } from "../components/PrepTimeCard";
import { OnlinePaymentsCard } from "../components/OnlinePaymentsCard";
import { MenuImportCard } from "../components/MenuImportCard";

// Restaurant self-service management — deliberately scoped to this one
// restaurant's own data (see CLAUDE.md's Current build scope: the
// founder-facing cross-restaurant admin panel stays deferred; this
// un-defers just the restaurant's-own-data slice of it).
export function ManageScreen() {
  const { auth } = useAuth();
  const { t } = useTranslation();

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

  // --- Happy Hour (see apps/restaurants/models.py's Deal — Happy Hour is
  // this same model, reframed; the old separate rush-hour-alert feature
  // is retired entirely, not kept alongside this) ---
  const [deals, setDeals] = useState<Deal[]>([]);
  const [dealsError, setDealsError] = useState<string | null>(null);
  const [showAddDealForm, setShowAddDealForm] = useState(false);
  const [editingDealId, setEditingDealId] = useState<number | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .listDeals(auth.token)
      .then(setDeals)
      .catch((err) => setDealsError(err instanceof ApiError ? err.detail : t("manage.dealsLoadError")));
  }, [auth]);

  const handleDealCreated = (deal: Deal) => {
    setDeals((prev) => [deal, ...prev]);
    setShowAddDealForm(false);
  };

  const handleDealUpdated = (deal: Deal) => {
    setDeals((prev) => prev.map((d) => (d.id === deal.id ? deal : d)));
    setEditingDealId(null);
  };

  const handleDealRemoved = (id: number) => {
    setDeals((prev) => prev.filter((d) => d.id !== id));
  };

  // --- Drivers (Stage 2 of the driver flow — the Queue tab's driver zones
  // read from this same roster; see CLAUDE.md's "Driver flow" section) ---
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [driversError, setDriversError] = useState<string | null>(null);
  const [showAddDriverForm, setShowAddDriverForm] = useState(false);
  const [editingDriverId, setEditingDriverId] = useState<number | null>(null);
  // The one freshly issued driver login link (create or regenerate),
  // shown once. Component state only — never persisted anywhere.
  const [issuedDriverLink, setIssuedDriverLink] = useState<{ name: string; url: string } | null>(null);

  // Strip token/login_url before a driver enters the roster state.
  const rosterEntry = ({ id, name, is_active }: Driver): Driver => ({ id, name, is_active });

  const handleDriverLinkIssued = (driver: DriverWithLink) => {
    setDrivers((prev) => prev.map((d) => (d.id === driver.id ? rosterEntry(driver) : d)));
    setIssuedDriverLink({ name: driver.name, url: driver.login_url });
  };

  useEffect(() => {
    if (!auth) return;
    api
      .listDrivers(auth.token)
      .then(setDrivers)
      .catch((err) => setDriversError(err instanceof ApiError ? err.detail : t("manage.driversLoadError")));
  }, [auth]);

  const handleDriverCreated = (driver: Driver | DriverWithLink) => {
    setDrivers((prev) => [...prev, rosterEntry(driver)].sort((a, b) => a.name.localeCompare(b.name)));
    setShowAddDriverForm(false);
    if ("login_url" in driver) setIssuedDriverLink({ name: driver.name, url: driver.login_url });
  };

  const handleDriverUpdated = (driver: Driver) => {
    setDrivers((prev) => prev.map((d) => (d.id === driver.id ? rosterEntry(driver) : d)));
    setEditingDriverId(null);
  };

  const handleDriverRemoved = (id: number) => {
    setDrivers((prev) => prev.filter((d) => d.id !== id));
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
      .catch((err) => setItemsError(err instanceof ApiError ? err.detail : t("manage.menuItemsLoadError")));
  }, [auth]);

  // --- Bundles (fixed-price combos built from the restaurant's own menu
  // items above — sits right after Menu items since it's built from that
  // same list; see CLAUDE.md's "Bundle meals" section) ---
  const [bundles, setBundles] = useState<Bundle[]>([]);
  const [bundlesError, setBundlesError] = useState<string | null>(null);
  const [showAddBundleForm, setShowAddBundleForm] = useState(false);
  const [editingBundleId, setEditingBundleId] = useState<number | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .listBundles(auth.token)
      .then(setBundles)
      .catch((err) => setBundlesError(err instanceof ApiError ? err.detail : t("manage.bundlesLoadError")));
  }, [auth]);

  const handleBundleCreated = (bundle: Bundle) => {
    setBundles((prev) => [...prev, bundle].sort((a, b) => a.name.localeCompare(b.name)));
    setShowAddBundleForm(false);
  };

  const handleBundleUpdated = (bundle: Bundle) => {
    setBundles((prev) => prev.map((b) => (b.id === bundle.id ? bundle : b)));
    setEditingBundleId(null);
  };

  const handleBundleRemoved = (id: number) => {
    setBundles((prev) => prev.filter((b) => b.id !== id));
  };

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
        <h2 className="text-label text-navy/50 mb-2">{t("manage.status")}</h2>
        {/* Same open/closed control as before — grey/green, not red,
            since closing is routine here, not destructive. `ps-1 pe-3`
            (logical padding, not `pl-1 pr-3`) and `rtl:-translate-x-5`
            alongside the base `translate-x-5` are the two pieces of this
            control that don't auto-mirror under `dir="rtl"` on their own —
            everything else here is `flex`/`gap`, which flips for free. */}
        {isActive !== null && (
          <button
            onClick={toggleActive}
            disabled={togglingActive}
            className={`flex items-center gap-2 rounded-full ps-1 pe-3 py-1 text-sm font-medium border transition-colors duration-150 disabled:opacity-50 ${
              isActive ? "border-healthy-green/30 text-healthy-green" : "border-navy/20 text-navy/50"
            }`}
          >
            <span
              className={`flex h-6 w-11 items-center rounded-full p-0.5 transition-colors duration-150 ${isActive ? "bg-healthy-green" : "bg-navy/20"}`}
            >
              <span
                className={`h-5 w-5 rounded-full bg-white shadow transition-transform duration-150 ${isActive ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0"}`}
              />
            </span>
            {isActive ? t("manage.open") : t("manage.closed")}
          </button>
        )}
      </Card>

      {/* Missed-order SMS escalation — right under open/closed, since both
          are "how this restaurant receives orders" settings. */}
      <OnlinePaymentsCard />

      <AlertPhoneCard />

      <PrepTimeCard />

      <ShareLinkCard token={auth.token} />

      <DashboardLinkCard />

      <DeliverySlotsSection token={auth.token} />

      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-label text-navy/50">{t("manage.dealsOffers")}</h2>
          {!showAddDealForm && (
            <button onClick={() => setShowAddDealForm(true)} className="text-sm font-medium text-mobility-blue">
              {t("manage.newDeal")}
            </button>
          )}
        </div>

        {dealsError && <p className="text-sm text-diversity-red mb-3">{dealsError}</p>}

        {showAddDealForm && (
          <DealForm token={auth.token} onSaved={handleDealCreated} onCancel={() => setShowAddDealForm(false)} />
        )}

        {deals.length === 0 && !dealsError && !showAddDealForm && (
          <p className="text-sm text-navy/40 py-6 text-center">{t("manage.noDealsYet")}</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {deals.map((deal) =>
            editingDealId === deal.id ? (
              <DealForm key={deal.id} token={auth.token} deal={deal} onSaved={handleDealUpdated} onCancel={() => setEditingDealId(null)} />
            ) : (
              <DealRow key={deal.id} token={auth.token} deal={deal} onEdit={() => setEditingDealId(deal.id)} onRemoved={handleDealRemoved} />
            ),
          )}
        </div>
      </Card>

      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-label text-navy/50">{t("manage.drivers")}</h2>
          {!showAddDriverForm && (
            <button onClick={() => setShowAddDriverForm(true)} className="text-sm font-medium text-mobility-blue">
              {t("manage.addDriver")}
            </button>
          )}
        </div>

        {driversError && <p className="text-sm text-diversity-red mb-3">{driversError}</p>}

        {issuedDriverLink && (
          <OneTimeLinkCard
            label={t("driverLink.label", { name: issuedDriverLink.name })}
            url={issuedDriverLink.url}
            whatsAppMessage={t("driverLink.message", {
              name: issuedDriverLink.name,
              restaurant: auth.restaurantName,
              url: issuedDriverLink.url,
            })}
            onDone={() => setIssuedDriverLink(null)}
          />
        )}

        {showAddDriverForm && (
          <DriverForm token={auth.token} onSaved={handleDriverCreated} onCancel={() => setShowAddDriverForm(false)} />
        )}

        {drivers.length === 0 && !driversError && !showAddDriverForm && (
          <p className="text-sm text-navy/40 py-6 text-center">{t("manage.noDriversYet")}</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {drivers.map((driver) =>
            editingDriverId === driver.id ? (
              <DriverForm key={driver.id} token={auth.token} driver={driver} onSaved={handleDriverUpdated} onCancel={() => setEditingDriverId(null)} />
            ) : (
              <DriverRow
                key={driver.id}
                token={auth.token}
                driver={driver}
                onEdit={() => setEditingDriverId(driver.id)}
                onUpdated={handleDriverUpdated}
                onRemoved={handleDriverRemoved}
                onLinkIssued={handleDriverLinkIssued}
              />
            ),
          )}
        </div>
      </Card>

      {/* Import menu from photo/PDF (Claude) — renders nothing when the
          backend has no Anthropic API key configured. */}
      <MenuImportCard
        token={auth.token}
        existingItems={items}
        onImported={(created) => setItems((prev) => [...prev, ...created].sort((a, b) => a.name.localeCompare(b.name)))}
      />

      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-label text-navy/50">{t("manage.menuItems")}</h2>
          {!showAddForm && (
            <button onClick={() => setShowAddForm(true)} className="text-sm font-medium text-mobility-blue">
              {t("manage.addItem")}
            </button>
          )}
        </div>

        {itemsError && <p className="text-sm text-diversity-red mb-3">{itemsError}</p>}

        {showAddForm && (
          <MenuItemForm token={auth.token} onSaved={handleCreated} onCancel={() => setShowAddForm(false)} />
        )}

        {items.length === 0 && !itemsError && !showAddForm && (
          <p className="text-sm text-navy/40 py-6 text-center">{t("manage.noMenuItemsYet")}</p>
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

      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-label text-navy/50">{t("manage.bundles")}</h2>
          {!showAddBundleForm && (
            <button onClick={() => setShowAddBundleForm(true)} className="text-sm font-medium text-mobility-blue">
              {t("manage.addBundle")}
            </button>
          )}
        </div>

        {bundlesError && <p className="text-sm text-diversity-red mb-3">{bundlesError}</p>}

        {showAddBundleForm && (
          <BundleForm token={auth.token} menuItems={items} onSaved={handleBundleCreated} onCancel={() => setShowAddBundleForm(false)} />
        )}

        {bundles.length === 0 && !bundlesError && !showAddBundleForm && (
          <p className="text-sm text-navy/40 py-6 text-center">{t("manage.noBundlesYet")}</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {bundles.map((bundle) =>
            editingBundleId === bundle.id ? (
              <BundleForm
                key={bundle.id}
                token={auth.token}
                menuItems={items}
                bundle={bundle}
                onSaved={handleBundleUpdated}
                onCancel={() => setEditingBundleId(null)}
              />
            ) : (
              <BundleRow
                key={bundle.id}
                token={auth.token}
                bundle={bundle}
                onEdit={() => setEditingBundleId(bundle.id)}
                onUpdated={handleBundleUpdated}
                onRemoved={handleBundleRemoved}
              />
            ),
          )}
        </div>
      </Card>
    </div>
  );
}
