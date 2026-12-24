import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { College, DropPoint } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";
import { CampusMap } from "../components/CampusMap";
import { Badge, Button, Card, Input, Sheet } from "../components/ui";
import { searchAddress, reverseGeocode, type PhotonSuggestion } from "../lib/photon";
import { haversineDistanceMeters, MAX_CUSTOM_LOCATION_DISTANCE_KM } from "../lib/geo";
import { CAMPUS_CENTER, type LatLng } from "../lib/mapLayout";

const SEARCH_DEBOUNCE_MS = 300;

export function LocationPickerScreen() {
  const [colleges, setColleges] = useState<College[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const { selected, selectCollege, selectCustom } = useDeliveryLocation();
  const navigate = useNavigate();
  // Optional `returnTo` (router state) — e.g. the "Order with friends"
  // sheet sends a student here to pick a drop-off and expects them back on
  // the menu, not at checkout. Absent = the original always-checkout flow.
  const returnTo = (useLocation().state as { returnTo?: string } | null)?.returnTo ?? "/checkout";

  useEffect(() => {
    api
      .listColleges()
      .then(setColleges)
      .catch(() => setError("Couldn't load campus locations. Is the backend running?"));
  }, []);

  // --- Search (type-ahead, forward geocoding via Photon) ---
  const [searchQuery, setSearchQuery] = useState("");
  const [suggestions, setSuggestions] = useState<PhotonSuggestion[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    abortRef.current?.abort();
    if (searchQuery.trim().length < 3) {
      setSuggestions([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    debounceRef.current = setTimeout(() => {
      const controller = new AbortController();
      abortRef.current = controller;
      searchAddress(searchQuery, CAMPUS_CENTER, controller.signal)
        .then(setSuggestions)
        .catch((err) => {
          if (err instanceof DOMException && err.name === "AbortError") return;
          setSuggestions([]);
        })
        .finally(() => setSearching(false));
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [searchQuery]);

  const handleSelectSuggestion = (suggestion: PhotonSuggestion) => {
    const distanceKm = haversineDistanceMeters([suggestion.lat, suggestion.lng], CAMPUS_CENTER) / 1000;
    if (distanceKm > MAX_CUSTOM_LOCATION_DISTANCE_KM) {
      setSearchError(
        `That's ${distanceKm.toFixed(1)} km from campus — custom locations must be within ${MAX_CUSTOM_LOCATION_DISTANCE_KM} km.`,
      );
      return;
    }
    setSearchError(null);
    setSuggestions([]);
    setSearchQuery("");
    selectCustom(suggestion.lat, suggestion.lng, suggestion.label);
    navigate(returnTo);
  };

  // --- Pin-drop / drag on the map ---
  const [pendingPin, setPendingPin] = useState<LatLng | null>(null);
  const [pendingAddress, setPendingAddress] = useState<string | null>(null);
  const [resolvingAddress, setResolvingAddress] = useState(false);

  useEffect(() => {
    if (!pendingPin) return;
    setResolvingAddress(true);
    setPendingAddress(null);
    let cancelled = false;
    reverseGeocode(pendingPin)
      .then((label) => {
        if (!cancelled) setPendingAddress(label ?? `${pendingPin[0].toFixed(5)}, ${pendingPin[1].toFixed(5)}`);
      })
      .catch(() => {
        if (!cancelled) setPendingAddress(`${pendingPin[0].toFixed(5)}, ${pendingPin[1].toFixed(5)}`);
      })
      .finally(() => {
        if (!cancelled) setResolvingAddress(false);
      });
    return () => {
      cancelled = true;
    };
  }, [pendingPin]);

  const pendingDistanceKm = pendingPin ? haversineDistanceMeters(pendingPin, CAMPUS_CENTER) / 1000 : 0;
  const pendingTooFar = pendingDistanceKm > MAX_CUSTOM_LOCATION_DISTANCE_KM;

  const confirmPendingPin = () => {
    if (!pendingPin || pendingTooFar || !pendingAddress) return;
    selectCustom(pendingPin[0], pendingPin[1], pendingAddress);
    setPendingPin(null);
    navigate(returnTo);
  };

  // --- Fixed college picker (unchanged) ---
  const handlePinTap = (college: College) => {
    if (college.drop_points.length === 1) {
      chooseDropPoint(college, college.drop_points[0]);
    } else {
      setExpandedId((current) => (current === college.id ? null : college.id));
    }
  };

  const chooseDropPoint = (college: College, dropPoint: DropPoint) => {
    selectCollege(college, dropPoint);
    // Always continues to checkout — this screen is reached both from the
    // cart (mid-order, a real cart is waiting) and from the header's
    // "change drop-off" affordance from anywhere in the app. Checkout's own
    // cartEmpty guard bounces back to /restaurants in the latter case, so
    // there's no wrong destination to special-case here.
    navigate(returnTo);
  };

  const selectedCollegeId = selected?.kind === "college" ? selected.college.id : undefined;
  const selectedDropPointId = selected?.kind === "college" ? selected.dropPoint.id : undefined;

  return (
    // -env(safe-area-inset-top): Layout's header grew by that amount to
    // clear the status bar/Dynamic Island (see Layout.tsx), so this
    // screen's own "fill the rest of the viewport" calc needs to shrink by
    // the same amount or it overshoots the bottom of the screen.
    <div className="flex flex-col h-[calc(100vh-57px-env(safe-area-inset-top))]">
      <div className="px-page pt-page pb-2">
        <h1 className="text-title text-navy">Where should we drop off?</h1>
        <p className="text-body text-navy/60 mt-1">Pick your college, search an address, or drop a pin on the map.</p>
      </div>

      {/* Search — type-ahead over Photon (see lib/photon.ts), biased to
          campus but not restricted to it: a real address anywhere within
          the geofence works, same "live" feel as Wolt/Uber Eats search. */}
      <div className="px-page pb-2 relative">
        <Input
          value={searchQuery}
          onChange={(e) => {
            setSearchQuery(e.target.value);
            setSearchError(null);
          }}
          placeholder="Search an address…"
          aria-label="Search an address"
        />
        {searchError && <p className="mt-1.5 text-sm text-diversity-red">{searchError}</p>}

        {(suggestions.length > 0 || searching) && searchQuery.trim().length >= 3 && (
          <Card padded={false} className="absolute left-page right-page z-20 mt-1 max-h-64 overflow-y-auto">
            {searching && suggestions.length === 0 ? (
              <p className="px-4 py-3 text-sm text-navy/40">Searching…</p>
            ) : (
              suggestions.map((suggestion, i) => (
                <button
                  key={i}
                  onClick={() => handleSelectSuggestion(suggestion)}
                  className="w-full text-left px-4 py-2.5 text-sm text-navy hover:bg-navy/5 border-b border-navy/5 last:border-0"
                >
                  {suggestion.label}
                </button>
              ))
            )}
          </Card>
        )}
      </div>

      {error && <p className="mx-page mt-2 text-sm text-diversity-red">{error}</p>}

      {/* Top half: real campus map (Leaflet + OpenStreetMap). College/block
          marker colors intentionally stay each college's own brand color
          (CLAUDE.md's color-quarantine rule) — only the chrome around the
          map (elevation, radius) moves onto the design system. Tapping
          empty map space (or dragging the resulting pin) drops a custom
          location — see CampusMap's customPin/onMapClick/onCustomPinDrag. */}
      {/* isolate: Leaflet's internal panes (tiles/markers/popups) carry
          their own z-index up to 600-700, well above the search dropdown's
          z-20 below. Without isolate, this Card's `relative` alone doesn't
          establish a new stacking context (position + z-index does; bare
          position doesn't), so those high z-index panes were comparing
          directly against the dropdown in the shared ancestor context and
          winning — a real bug, reproduced live, not just a theoretical
          concern. isolate scopes all of Leaflet's internal stacking inside
          this Card, so it can never outrank a sibling regardless of how
          high any internal Leaflet z-index ever gets. */}
      <Card padded={false} className="relative isolate mx-page mt-2 aspect-[4/3] overflow-hidden">
        {colleges && (
          <CampusMap
            colleges={colleges}
            expandedId={expandedId}
            selectedCollegeId={selectedCollegeId}
            selectedDropPointId={selectedDropPointId}
            onCollegeTap={handlePinTap}
            onDropPointTap={chooseDropPoint}
            customPin={pendingPin}
            onMapClick={(lat, lng) => setPendingPin([lat, lng])}
            onCustomPinDrag={(lat, lng) => setPendingPin([lat, lng])}
          />
        )}
      </Card>

      {/* Bottom half: mirrored list */}
      <div className="flex-1 overflow-y-auto mt-3 px-page pb-6 space-y-sm">
        {!colleges && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading campus map…</p>}

        {colleges?.map((college) => {
          const isMultiPoint = college.drop_points.length > 1;
          const isExpanded = expandedId === college.id;

          return (
            <Card key={college.id} padded={false} className="overflow-hidden">
              <button
                onClick={() => handlePinTap(college)}
                className="w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-navy/5 transition-colors duration-150"
              >
                <span className="h-8 w-8 rounded-full flex items-center justify-center text-white text-sm font-bold shrink-0" style={{ backgroundColor: college.primary_color }}>
                  {college.name[0]}
                </span>
                <span className="flex-1">
                  <span className="block font-medium text-navy">{college.name}</span>
                  <span className="block text-sm text-navy/50">{college.mascot}</span>
                </span>
                {isMultiPoint && (
                  <span className={`text-navy/30 transition-transform duration-150 ${isExpanded ? "rotate-180" : ""}`}>&#9662;</span>
                )}
                {selectedCollegeId === college.id && !isMultiPoint && (
                  <Badge color={college.primary_color}>Selected</Badge>
                )}
              </button>

              {isMultiPoint && isExpanded && (
                <div className="flex gap-2 px-4 pb-3 flex-wrap">
                  {college.drop_points.map((dp) => {
                    const isSelected = selectedDropPointId === dp.id;
                    return (
                      <button
                        key={dp.id}
                        onClick={() => chooseDropPoint(college, dp)}
                        className={`px-3 py-1.5 rounded-full text-sm font-medium border transition-colors duration-150 ${
                          isSelected
                            ? "text-white border-transparent"
                            : "text-navy/70 border-navy/20 hover:border-navy/40"
                        }`}
                        style={isSelected ? { backgroundColor: college.primary_color } : undefined}
                      >
                        Block {dp.block_label}
                      </button>
                    );
                  })}
                </div>
              )}
            </Card>
          );
        })}
      </div>

      <Sheet open={!!pendingPin} onClose={() => setPendingPin(null)} title="Use this location?">
        <p className="text-body text-navy/70 mb-1">
          {resolvingAddress ? "Locating address…" : pendingAddress}
        </p>
        {pendingTooFar && (
          <p className="text-sm text-diversity-red mb-3">
            That's {pendingDistanceKm.toFixed(1)} km from campus — must be within {MAX_CUSTOM_LOCATION_DISTANCE_KM} km.
          </p>
        )}
        <div className="flex gap-2 mt-4">
          <Button variant="secondary" fullWidth onClick={() => setPendingPin(null)}>
            Cancel
          </Button>
          <Button variant="primary" fullWidth onClick={confirmPendingPin} disabled={resolvingAddress || pendingTooFar}>
            Use this location
          </Button>
        </div>
      </Sheet>
    </div>
  );
}
