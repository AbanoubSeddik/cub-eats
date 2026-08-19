import type { ReactNode } from "react";
import type { Order } from "../lib/types";
import { OrderCard } from "./OrderCard";

interface Props {
  order: Order;
  isDragging: boolean;
  onDragStart: () => void;
  onDragEnd: () => void;
  onUpdated: (order: Order) => void;
  onRemoved: (orderId: number) => void;
  // Only used inside a driver zone — an explicit "Remove from zone" link,
  // the non-drag alternative to dragging a card back out (see CLAUDE.md's
  // Driver flow Stage 2: "support dragging back out (or an explicit remove
  // action)").
  footer?: ReactNode;
}

// Shared by both drop-target regions (the unassigned list and each driver
// zone) so the drag mechanics live in exactly one place — OrderCard itself
// stays untouched, wrapped rather than modified.
export function DraggableOrderCard({ order, isDragging, onDragStart, onDragEnd, onUpdated, onRemoved, footer }: Props) {
  return (
    <div
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData("text/plain", String(order.id));
        e.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
      className={`cursor-grab active:cursor-grabbing transition-opacity duration-150 ${isDragging ? "opacity-40" : ""}`}
    >
      <OrderCard order={order} onUpdated={onUpdated} onRemoved={onRemoved} />
      {footer}
    </div>
  );
}
