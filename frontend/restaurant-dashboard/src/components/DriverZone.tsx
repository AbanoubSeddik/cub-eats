import { useState, type DragEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Driver, Order } from "../lib/types";
import { Button } from "./ui";
import { DraggableOrderCard } from "./DraggableOrderCard";

interface Props {
  token: string;
  driver: Driver;
  orders: Order[];
  draggedOrderId: number | null;
  onOrderDragStart: (orderId: number) => void;
  onOrderDragEnd: () => void;
  onOrderUpdated: (order: Order) => void;
  onOrderRemoved: (orderId: number) => void;
  onDispatched: (orders: Order[]) => void;
}

// The one new visual pattern this stage introduces (per CLAUDE.md) — a
// dashed-border drop target, everything else (Card-style spacing, Button)
// reused as-is. Native HTML5 drag-and-drop (draggable + dataTransfer), no
// new dependency — this is a desktop/tablet staff tool, not the mobile-
// first student app, so the plain browser API is sufficient.
export function DriverZone({
  token,
  driver,
  orders,
  draggedOrderId,
  onOrderDragStart,
  onOrderDragEnd,
  onOrderUpdated,
  onOrderRemoved,
  onDispatched,
}: Props) {
  const { t } = useTranslation();
  const [dragOver, setDragOver] = useState(false);
  const [assignError, setAssignError] = useState<string | null>(null);
  const [dispatching, setDispatching] = useState(false);
  const [dispatchError, setDispatchError] = useState<string | null>(null);

  const assign = async (orderId: number) => {
    setAssignError(null);
    try {
      const updated = await api.assignOrder(token, orderId, driver.id);
      onOrderUpdated(updated);
    } catch (err) {
      setAssignError(err instanceof ApiError ? err.detail : t("driverZone.assignError"));
    }
  };

  const unassign = async (orderId: number) => {
    setAssignError(null);
    try {
      const updated = await api.unassignOrder(token, orderId);
      onOrderUpdated(updated);
    } catch (err) {
      setAssignError(err instanceof ApiError ? err.detail : t("driverZone.unassignError"));
    }
  };

  const dispatch = async () => {
    setDispatching(true);
    setDispatchError(null);
    try {
      const dispatched = await api.dispatchDriver(token, driver.id);
      onDispatched(dispatched);
    } catch (err) {
      setDispatchError(err instanceof ApiError ? err.detail : t("driverZone.dispatchError"));
    } finally {
      setDispatching(false);
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    const orderId = Number(e.dataTransfer.getData("text/plain"));
    if (orderId) assign(orderId);
  };

  return (
    <div
      onDragEnter={() => setDragOver(true)}
      onDragOver={(e) => e.preventDefault()}
      onDragLeave={(e) => {
        // Standard technique to avoid flicker from child dragenter/
        // dragleave bubbling — only clear the highlight once the pointer
        // actually leaves the zone's own bounding box, not just moves
        // between cards inside it.
        if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragOver(false);
      }}
      onDrop={handleDrop}
      className={`rounded-card border-2 border-dashed p-3 transition-colors duration-150 ${
        dragOver ? "border-mobility-blue bg-mobility-blue/5" : "border-navy/20"
      }`}
    >
      <div className="flex items-center justify-between mb-2 gap-2">
        <div>
          <p className="text-base font-semibold text-navy">{driver.name}</p>
          <p className="text-xs text-navy/40">{t("driverZone.ordersAssigned", { count: orders.length })}</p>
        </div>
        <Button variant="primary" onClick={dispatch} disabled={dispatching || orders.length === 0}>
          {dispatching ? t("driverZone.dispatching") : t("common.outForDelivery")}
        </Button>
      </div>

      {assignError && <p className="text-sm text-diversity-red mb-2">{assignError}</p>}
      {dispatchError && <p className="text-sm text-diversity-red mb-2">{dispatchError}</p>}

      {orders.length === 0 ? (
        <p className="text-sm text-navy/35 py-4 text-center">{t("driverZone.dropHint")}</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-1 xl:grid-cols-2">
          {orders.map((order) => (
            <DraggableOrderCard
              key={order.id}
              order={order}
              isDragging={draggedOrderId === order.id}
              onDragStart={() => onOrderDragStart(order.id)}
              onDragEnd={onOrderDragEnd}
              onUpdated={onOrderUpdated}
              onRemoved={onOrderRemoved}
              footer={
                <button onClick={() => unassign(order.id)} className="mt-1 text-xs font-medium text-navy/50 hover:text-navy">
                  {t("driverZone.removeFromZone")}
                </button>
              }
            />
          ))}
        </div>
      )}
    </div>
  );
}
