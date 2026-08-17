import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { College, DropPoint } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";
import { CampusMap } from "../components/CampusMap";
import { Badge, Card } from "../components/ui";

export function LocationPickerScreen() {
  const [colleges, setColleges] = useState<College[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const { selected, select } = useDeliveryLocation();
  const navigate = useNavigate();

  useEffect(() => {
    api
      .listColleges()
      .then(setColleges)
      .catch(() => setError("Couldn't load campus locations. Is the backend running?"));
  }, []);

  const handlePinTap = (college: College) => {
    if (college.drop_points.length === 1) {
      chooseDropPoint(college, college.drop_points[0]);
    } else {
      setExpandedId((current) => (current === college.id ? null : college.id));
    }
  };

  const chooseDropPoint = (college: College, dropPoint: DropPoint) => {
    select(college, dropPoint);
    // Always continues to checkout — this screen is reached both from the
    // cart (mid-order, a real cart is waiting) and from the header's
    // "change drop-off" affordance from anywhere in the app. Checkout's own
    // cartEmpty guard bounces back to /restaurants in the latter case, so
    // there's no wrong destination to special-case here.
    navigate("/checkout");
  };

  return (
    // -env(safe-area-inset-top): Layout's header grew by that amount to
    // clear the status bar/Dynamic Island (see Layout.tsx), so this
    // screen's own "fill the rest of the viewport" calc needs to shrink by
    // the same amount or it overshoots the bottom of the screen.
    <div className="flex flex-col h-[calc(100vh-57px-env(safe-area-inset-top))]">
      <div className="px-page pt-page pb-2">
        <h1 className="text-title text-navy">Where should we drop off?</h1>
        <p className="text-body text-navy/60 mt-1">Pick your college — tap Krupp or Mercator for a specific block.</p>
      </div>

      {error && <p className="mx-page mt-2 text-sm text-diversity-red">{error}</p>}

      {/* Top half: real campus map (Leaflet + OpenStreetMap). College/block
          marker colors intentionally stay each college's own brand color
          (CLAUDE.md's color-quarantine rule) — only the chrome around the
          map (elevation, radius) moves onto the design system. */}
      <Card padded={false} className="relative mx-page mt-2 aspect-[4/3] overflow-hidden">
        {colleges && (
          <CampusMap
            colleges={colleges}
            expandedId={expandedId}
            selectedCollegeId={selected?.college.id}
            selectedDropPointId={selected?.dropPoint.id}
            onCollegeTap={handlePinTap}
            onDropPointTap={chooseDropPoint}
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
                {selected?.college.id === college.id && !isMultiPoint && (
                  <Badge color={college.primary_color}>Selected</Badge>
                )}
              </button>

              {isMultiPoint && isExpanded && (
                <div className="flex gap-2 px-4 pb-3 flex-wrap">
                  {college.drop_points.map((dp) => {
                    const isSelected = selected?.dropPoint.id === dp.id;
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
    </div>
  );
}
