import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type GroupLineInput } from "../lib/api";
import { openTicketedSocket } from "../lib/ws";
import type { GroupLine, GroupPreview, GroupState, RestaurantMenu } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { formatSlot } from "../lib/slotTime";
import { Button, Card } from "../components/ui";

// Reconnect backoff for the live cart socket — same capped-exponential
// shape as OrderStatusScreen's tracking socket.
const MAX_BACKOFF_MS = 15_000;

export function groupDropOffLabel(group: Pick<GroupState, "drop_point" | "custom_address">): string {
  if (group.drop_point) {
    return group.drop_point.block_label
      ? `${group.drop_point.college_name} — Block ${group.drop_point.block_label}`
      : group.drop_point.college_name;
  }
  return group.custom_address ?? "Custom location";
}

function euros(amount: string): string {
  return `€${parseFloat(amount).toFixed(2)}`;
}

/**
 * /g/:code — the shared cart of a group order (see the backend's
 * apps/groups). One screen for every stage, so a shared link always lands
 * somewhere meaningful:
 *   - not a member yet → "Alex invited you" + Join (OTP login, if needed,
 *     already happened via RequireAuth, which returns here afterwards)
 *   - open → everyone adds/edits their own lines, sees everyone else's
 *     live, with per-person subtotals for settling up afterwards
 *   - locked → frozen while the host pays
 *   - checked_out → link to the one resulting order's tracking
 *
 * Live updates arrive over a members-only WebSocket as full-state
 * snapshots; REST responses to this client's own actions update the
 * screen immediately too, so it never waits on the socket for its own
 * changes.
 */
export function GroupScreen() {
  const { code = "" } = useParams<{ code: string }>();
  const { auth } = useAuth();
  const navigate = useNavigate();
  const [group, setGroup] = useState<GroupState | null>(null);
  const [preview, setPreview] = useState<GroupPreview | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState(false);
  const [menu, setMenu] = useState<RestaurantMenu | null>(null);
  const [copied, setCopied] = useState(false);
  const [editingNoteId, setEditingNoteId] = useState<number | null>(null);
  const [noteDraft, setNoteDraft] = useState("");
  const meRef = useRef<GroupState["me"]>(undefined);

  const applyState = useCallback((next: GroupState) => {
    // WS snapshots carry no `me` (they're identical for every member) —
    // keep the one from the last REST response.
    if (next.me) meRef.current = next.me;
    setGroup({ ...next, me: next.me ?? meRef.current });
    setPreview(null);
  }, []);

  const load = useCallback(async () => {
    if (!auth) return;
    try {
      const result = await api.getGroup(auth.token, code);
      if (result.is_member) applyState(result);
      else setPreview(result);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setNotFound(true);
      else setError("Couldn't load this group order.");
    }
  }, [auth, code, applyState]);

  useEffect(() => {
    load();
  }, [load]);

  const isMember = !!group;
  const restaurantId = group?.restaurant.id;

  useEffect(() => {
    if (!restaurantId) return;
    api.getRestaurantMenu(restaurantId).then(setMenu).catch(() => {});
  }, [restaurantId]);

  // Members-only live socket (the server closes it with 4004 for anyone
  // else). Opened only once we know we're a member. Every connect attempt
  // first POSTs for a fresh single-use ticket (lib/ws.ts) — the group code
  // is no longer in the WS path, it's bound into the ticket. Ticket 404 /
  // close 4004 = no longer a member → stop; ticket 401 / close 4401 =
  // session ended → logged out.
  const sessionToken = auth?.token;
  useEffect(() => {
    if (!sessionToken || !isMember) return;
    return openTicketedSocket({
      token: sessionToken,
      fetchTicket: () => api.getGroupWsTicket(sessionToken, code),
      path: "/ws/groups/",
      backoffMs: (attempt) => Math.min(1000 * 2 ** attempt, MAX_BACKOFF_MS),
      onOpen: ({ reconnected }) => {
        setLive(true);
        if (reconnected) load(); // catch up on anything missed while disconnected
      },
      onMessage: (event) => {
        const msg = JSON.parse(event.data);
        if (msg.event === "group.state") applyState(msg.group as GroupState);
      },
      onDisconnect: () => setLive(false),
      onStop: () => setLive(false),
    });
  }, [sessionToken, isMember, code, load, applyState]);

  if (!auth) return null;
  const token = auth.token;

  const run = async (action: () => Promise<GroupState | void>) => {
    setBusy(true);
    setError(null);
    try {
      const next = await action();
      if (next) applyState(next);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  };

  if (notFound) {
    return (
      <div className="px-page py-page text-center">
        <p className="text-title text-navy mb-2">Group order not found</p>
        <p className="text-body text-navy/60 mb-5">The link may be mistyped. Ask whoever shared it to send it again.</p>
        <Button variant="primary" onClick={() => navigate("/restaurants")}>
          Browse restaurants
        </Button>
      </div>
    );
  }

  if (preview) {
    const ended = preview.status !== "open";
    return (
      <div className="px-page py-page">
        <Card className="text-center">
          <p className="text-label text-navy/50 mb-1">Group order</p>
          <h1 className="text-title text-navy mb-2">{preview.restaurant.name}</h1>
          <p className="text-body text-navy/70 mb-1">
            {preview.host_name ?? "A friend"} invited you to order together.
          </p>
          <p className="text-sm text-navy/50 mb-5">
            {preview.member_count} {preview.member_count === 1 ? "person" : "people"} in so far
            {preview.scheduled_for ? ` · delivery ${formatSlot(preview.scheduled_for)}` : ""}
          </p>
          {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
          {preview.joinable ? (
            <Button variant="primary" fullWidth disabled={busy} onClick={() => run(() => api.joinGroup(token, code))}>
              {busy ? "Joining…" : "Join group order"}
            </Button>
          ) : (
            <p className="text-sm font-medium text-navy">
              {ended
                ? preview.status === "locked"
                  ? "The host is already checking out — it's too late to join."
                  : "This group order has ended."
                : "This group order is full."}
            </p>
          )}
        </Card>
      </div>
    );
  }

  if (!group) {
    return <p className="text-sm text-navy/40 py-10 text-center">{error ?? "Loading…"}</p>;
  }

  const me = group.me;
  const isHost = !!me?.is_host;
  const open = group.status === "open";
  const shareUrl = `${window.location.origin}/g/${group.code}`;
  const shareText = `Join my ${group.restaurant.name} order on CUB Eats — add your food here: ${shareUrl}`;
  const hasUnavailable = group.lines.some((l) => !l.available);
  const membersById = new Map(group.members.map((m) => [m.id, m]));

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard permission denied — the link is shown on screen to copy by hand.
    }
  };

  const addLine = (line: GroupLineInput) => run(() => api.addGroupLine(token, code, line));

  const lockAndCheckout = async () => {
    setBusy(true);
    setError(null);
    try {
      applyState(await api.lockGroup(token, code));
      navigate(`/g/${code}/checkout`);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't lock the cart. Try again.");
      setBusy(false);
    }
  };

  const saveNote = (line: GroupLine) => {
    setEditingNoteId(null);
    if (noteDraft.trim() === line.notes) return;
    run(() => api.updateGroupLine(token, code, line.id, { notes: noteDraft.trim() }));
  };

  const ended = group.status === "cancelled" || group.status === "expired";

  return (
    <div className="px-page py-page pb-10">
      <div className="flex items-center justify-between mb-2">
        <button onClick={() => navigate(`/restaurants/${group.restaurant.id}`)} className="text-sm text-navy/60">
          &larr; {group.restaurant.name}
        </button>
        {/* WS connection indicator — Mobility Blue is allowed for "live". */}
        <span className="text-xs text-navy/40 flex items-center gap-1.5">
          <span className={`inline-block h-1.5 w-1.5 rounded-full ${live ? "bg-mobility-blue" : "bg-navy/20"}`} />
          {live ? "Live" : "Connecting…"}
        </span>
      </div>

      <Card className="mb-sm">
        <p className="text-label text-navy/50">Group order{isHost ? " · you're the host" : ""}</p>
        <h1 className="text-title text-navy">{group.restaurant.name}</h1>
        <p className="text-sm text-navy/70 mt-1">
          To {groupDropOffLabel(group)} · {group.scheduled_for ? formatSlot(group.scheduled_for) : "ASAP"}
        </p>
        <p className="text-sm text-navy/50 mt-1">
          {group.members.map((m) => m.display_name + (m.is_host ? " (host)" : "")).join(", ")} · {group.members.length}/
          {group.max_members}
        </p>
      </Card>

      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      {group.status === "checked_out" && group.order_id && (
        <Card className="mb-sm text-center">
          <p className="text-title text-navy mb-1">Order placed</p>
          <p className="text-sm text-navy/60 mb-4">
            {isHost ? "You" : (group.members.find((m) => m.is_host)?.display_name ?? "The host")} placed one order for everyone.
            Pay for your own food on delivery — see the per-person totals below.
          </p>
          <Button variant="primary" fullWidth onClick={() => navigate(`/orders/${group.order_id}`, { state: { groupMember: !isHost } })}>
            Track order
          </Button>
        </Card>
      )}

      {ended && (
        <Card className="mb-sm text-center">
          <p className="text-title text-navy mb-1">{group.status === "cancelled" ? "Group order cancelled" : "Group order expired"}</p>
          <p className="text-sm text-navy/60">
            {group.status === "cancelled" ? "The host cancelled it — nothing was ordered." : "Nobody touched it for a while, so it closed. Nothing was ordered."}
          </p>
        </Card>
      )}

      {open && (
        <Card className="mb-sm">
          <h2 className="text-label text-navy/50 mb-2">Invite friends</h2>
          <div className="flex gap-2 mb-2">
            <a
              href={`https://wa.me/?text=${encodeURIComponent(shareText)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="flex-1 inline-flex items-center justify-center rounded-full border border-navy/25 px-4 py-2 text-sm font-semibold text-navy hover:bg-navy/5"
            >
              Share via WhatsApp
            </a>
            <button
              onClick={copyLink}
              className="flex-1 inline-flex items-center justify-center rounded-full border border-navy/25 px-4 py-2 text-sm font-semibold text-navy hover:bg-navy/5"
            >
              {copied ? "Copied!" : "Copy link"}
            </button>
          </div>
          <p className="text-xs text-navy/40 break-all select-all">{shareUrl}</p>
        </Card>
      )}

      {group.status === "locked" && (
        <Card className="mb-sm">
          <p className="text-sm font-medium text-navy">
            {isHost
              ? "Cart locked — nobody can change it while you pay."
              : `${group.members.find((m) => m.is_host)?.display_name ?? "The host"} is checking out. The cart is locked.`}
          </p>
        </Card>
      )}

      {/* The shared cart, one block per person — doubles as the "who owes
          what" breakdown for settling up after delivery. */}
      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Shared cart</h2>
        {group.lines.length === 0 && <p className="text-sm text-navy/40 py-3 text-center">Nothing yet — add something below.</p>}
        {group.subtotals
          .filter((s) => s.item_count > 0)
          .map((subtotal) => {
            const member = membersById.get(subtotal.member_id);
            const mine = subtotal.member_id === me?.member_id;
            const lines = group.lines.filter((l) => l.member_id === subtotal.member_id);
            return (
              <div key={subtotal.member_id} className="py-2 border-t border-navy/10 first:border-t-0">
                <div className="flex justify-between text-sm font-semibold text-navy mb-1">
                  <span>
                    {mine ? "You" : subtotal.display_name}
                    {member?.is_host && <span className="font-normal text-navy/50"> · host</span>}
                  </span>
                  <span className="text-price">{euros(subtotal.amount)}</span>
                </div>
                <ul className="space-y-1.5">
                  {lines.map((line) => (
                    <li key={line.id} className={line.available ? "" : "opacity-60"}>
                      <div className="flex items-center justify-between gap-2 text-sm text-navy/80">
                        <span className="flex-1 min-w-0">
                          {line.quantity}&times; {line.kind === "bundle" && <span className="text-navy/50">[Bundle] </span>}
                          {line.name}
                        </span>
                        {mine && open ? (
                          <span className="flex items-center gap-2 shrink-0">
                            <button
                              aria-label="Decrease quantity"
                              disabled={busy}
                              onClick={() => run(() => api.updateGroupLine(token, code, line.id, { quantity: line.quantity - 1 }))}
                              className="h-7 w-7 rounded-full border border-navy/20 text-navy"
                            >
                              −
                            </button>
                            <button
                              aria-label="Increase quantity"
                              disabled={busy}
                              onClick={() => run(() => api.updateGroupLine(token, code, line.id, { quantity: line.quantity + 1 }))}
                              className="h-7 w-7 rounded-full border border-navy/20 text-navy"
                            >
                              +
                            </button>
                          </span>
                        ) : (
                          isHost &&
                          open && (
                            <button
                              disabled={busy}
                              onClick={() => run(() => api.removeGroupLine(token, code, line.id))}
                              className="text-xs font-medium text-diversity-red shrink-0"
                            >
                              Remove
                            </button>
                          )
                        )}
                        <span className="w-16 text-right shrink-0">{euros(line.line_total)}</span>
                      </div>
                      {line.bundle_items.length > 0 && (
                        <p className="text-xs text-navy/50">{line.bundle_items.map((c) => `${c.quantity}× ${c.name}`).join(", ")}</p>
                      )}
                      {!line.available && <p className="text-xs text-diversity-red">No longer available — remove it to check out.</p>}
                      {editingNoteId === line.id ? (
                        <input
                          autoFocus
                          value={noteDraft}
                          maxLength={200}
                          onChange={(e) => setNoteDraft(e.target.value)}
                          onBlur={() => saveNote(line)}
                          onKeyDown={(e) => e.key === "Enter" && saveNote(line)}
                          placeholder="e.g. no onions"
                          className="mt-1 w-full rounded-input border border-navy/15 px-3 py-1.5 text-sm"
                        />
                      ) : line.notes ? (
                        <p className="text-xs text-navy/50 italic">
                          "{line.notes}"
                          {mine && open && (
                            <button
                              onClick={() => {
                                setNoteDraft(line.notes);
                                setEditingNoteId(line.id);
                              }}
                              className="not-italic ml-2 font-medium text-navy/70"
                            >
                              Edit
                            </button>
                          )}
                        </p>
                      ) : (
                        mine &&
                        open &&
                        line.kind === "menu_item" && (
                          <button
                            onClick={() => {
                              setNoteDraft("");
                              setEditingNoteId(line.id);
                            }}
                            className="text-xs font-medium text-navy/60"
                          >
                            + Add note
                          </button>
                        )
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        <div className="flex justify-between text-sm font-semibold text-navy border-t border-navy/10 pt-2 mt-1">
          <span>Food total (paid on delivery)</span>
          <span className="text-price">{euros(group.total)}</span>
        </div>
      </Card>

      {open && menu && (
        <Card className="mb-sm">
          <h2 className="text-label text-navy/50 mb-2">Add your food</h2>
          {!menu.is_active && <p className="text-sm text-diversity-red mb-2">{menu.name} is closed right now.</p>}
          <ul className="divide-y divide-navy/10">
            {menu.bundles.map((bundle) => (
              <li key={`b${bundle.id}`} className="flex items-center justify-between gap-3 py-2">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-navy">
                    <span className="text-navy/50">[Bundle] </span>
                    {bundle.name}
                  </p>
                  <p className="text-xs text-navy/50 truncate">{bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}</p>
                  <p className="text-price text-navy/70 text-sm">€{bundle.price}</p>
                </div>
                <Button variant="secondary" size="sm" disabled={busy || !menu.is_active} onClick={() => addLine({ bundle_id: bundle.id, quantity: 1 })}>
                  Add
                </Button>
              </li>
            ))}
            {menu.menu_items.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <div>
                  <p className="text-sm font-medium text-navy">{item.name}</p>
                  <p className="text-price text-navy/70 text-sm">€{item.price}</p>
                </div>
                <Button variant="secondary" size="sm" disabled={busy || !menu.is_active} onClick={() => addLine({ menu_item_id: item.id, quantity: 1 })}>
                  Add
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {isHost && open && (
        <>
          <Button variant="primary" fullWidth disabled={busy || group.lines.length === 0 || hasUnavailable} onClick={lockAndCheckout}>
            Lock cart &amp; check out
          </Button>
          <p className="text-xs text-navy/50 text-center mt-1.5 mb-3">Locking stops changes while you pay. You can unlock again.</p>
          <button
            disabled={busy}
            onClick={() => window.confirm("Cancel this group order for everyone?") && run(() => api.cancelGroup(token, code))}
            className="w-full text-center text-sm text-diversity-red font-medium py-2"
          >
            Cancel group order
          </button>
        </>
      )}

      {isHost && group.status === "locked" && (
        <div className="space-y-2">
          <Button variant="primary" fullWidth disabled={busy} onClick={() => navigate(`/g/${code}/checkout`)}>
            Continue to checkout
          </Button>
          <Button variant="secondary" fullWidth disabled={busy} onClick={() => run(() => api.unlockGroup(token, code))}>
            Unlock cart
          </Button>
        </div>
      )}

      {!isHost && open && (
        <button
          disabled={busy}
          onClick={async () => {
            if (!window.confirm("Leave this group order? Your items will be removed.")) return;
            setBusy(true);
            try {
              await api.leaveGroup(token, code);
              navigate("/restaurants");
            } catch (err) {
              setError(err instanceof ApiError ? err.detail : "Couldn't leave. Try again.");
              setBusy(false);
            }
          }}
          className="w-full text-center text-sm text-navy/60 font-medium py-2"
        >
          Leave group order
        </button>
      )}

      {(ended || group.status === "checked_out") && (
        <p className="text-center mt-2">
          <Link to="/restaurants" className="text-sm text-navy/60">
            Back to restaurants
          </Link>
        </p>
      )}
    </div>
  );
}
