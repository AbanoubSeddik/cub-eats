import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { College, DropPoint } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";
import { CampusMap } from "../components/CampusMap";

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
    navigate("/restaurants");
  };

  return (
    <div className="flex flex-col h-[calc(100vh-57px)]">
      <div className="px-4 pt-4 pb-2">
        <h1 className="text-xl font-bold text-neutral-900">Where should we drop off?</h1>
        <p className="text-sm text-neutral-500 mt-0.5">Pick your college — tap Krupp or Mercator for a specific block.</p>
      </div>

      {error && <p className="mx-4 mt-2 text-sm text-red-600">{error}</p>}

      {/* Top half: real campus map (Leaflet + OpenStreetMap) */}
      <div className="relative mx-4 mt-2 aspect-[4/3] rounded-2xl overflow-hidden border border-neutral-200">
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
      </div>

      {/* Bottom half: mirrored list */}
      <div className="flex-1 overflow-y-auto mt-3 px-4 pb-6 space-y-2">
        {!colleges && !error && <p className="text-sm text-neutral-400 py-6 text-center">Loading campus map…</p>}

        {colleges?.map((college) => {
          const isMultiPoint = college.drop_points.length > 1;
          const isExpanded = expandedId === college.id;

          return (
            <div key={college.id} className="rounded-xl border border-neutral-200 bg-white overflow-hidden">
              <button
                onClick={() => handlePinTap(college)}
                className="w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-neutral-50"
              >
                <span className="h-8 w-8 rounded-full flex items-center justify-center text-white text-sm font-bold shrink-0" style={{ backgroundColor: college.primary_color }}>
                  {college.name[0]}
                </span>
                <span className="flex-1">
                  <span className="block font-medium text-neutral-900">{college.name}</span>
                  <span className="block text-xs text-neutral-500">{college.mascot}</span>
                </span>
                {isMultiPoint && (
                  <span className={`text-neutral-400 transition-transform ${isExpanded ? "rotate-180" : ""}`}>&#9662;</span>
                )}
                {selected?.college.id === college.id && !isMultiPoint && <SelectedBadge />}
              </button>

              {isMultiPoint && isExpanded && (
                <div className="flex gap-2 px-4 pb-3 flex-wrap">
                  {college.drop_points.map((dp) => {
                    const isSelected = selected?.dropPoint.id === dp.id;
                    return (
                      <button
                        key={dp.id}
                        onClick={() => chooseDropPoint(college, dp)}
                        className={`px-3 py-1.5 rounded-full text-sm font-medium border transition-colors ${
                          isSelected
                            ? "text-white border-transparent"
                            : "text-neutral-700 border-neutral-300 hover:border-neutral-400"
                        }`}
                        style={isSelected ? { backgroundColor: college.primary_color } : undefined}
                      >
                        Block {dp.block_label}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function SelectedBadge() {
  return (
    <span className="text-xs font-semibold text-emerald-700 bg-emerald-100 px-2 py-0.5 rounded-full">Selected</span>
  );
}
