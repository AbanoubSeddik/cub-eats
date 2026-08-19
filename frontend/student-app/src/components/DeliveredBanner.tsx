/** Terminal "delivered" treatment — deliberately calmer than
 * OutForDeliveryBanner (that one exists because the student needs to act;
 * this one is just confirming something that already happened, no action
 * required). Flagged choice: stays on the normal tracking layout instead of
 * replacing the whole screen like refused/cancelled/expired do — this is
 * the successful path, not an exit, so the items/delivery cards below still
 * read as a receipt rather than needing to disappear behind a full-screen
 * message. */
export function DeliveredBanner() {
  return (
    <div className="mb-sm rounded-card bg-healthy-green/10 border border-healthy-green/30 px-5 py-4 text-center">
      <p className="text-title text-healthy-green mb-0.5">Delivered</p>
      <p className="text-sm text-navy/60">Enjoy your food!</p>
    </div>
  );
}
