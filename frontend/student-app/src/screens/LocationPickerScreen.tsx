import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { computeCollegePositions, SUB_PIN_OFFSETS } from "../lib/mapLayout";
import type { College, DropPoint } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";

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

  const positions = useMemo(() => computeCollegePositions(colleges ?? []), [colleges]);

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

      {/* Top half: stylized campus illustration */}
      <div className="relative mx-4 mt-2 aspect-[4/3] rounded-2xl overflow-hidden bg-gradient-to-b from-emerald-50 to-emerald-100 border border-emerald-200">
        <CampusIllustration />

        {colleges?.map((college) => {
          const pos = positions[college.id];
          if (!pos) return null;
          const isExpanded = expandedId === college.id;
          const isMultiPoint = college.drop_points.length > 1;

          return (
            <div key={college.id}>
              <Pin
                label={college.name[0]}
                color={college.primary_color}
                xPct={pos.xPct}
                yPct={pos.yPct}
                selected={selected?.college.id === college.id && !isExpanded}
                onClick={() => handlePinTap(college)}
                title={college.name}
              />

              {isMultiPoint &&
                isExpanded &&
                college.drop_points.map((dp) => {
                  const offset = dp.block_label ? SUB_PIN_OFFSETS[dp.block_label] : undefined;
                  if (!offset) return null;
                  return (
                    <Pin
                      key={dp.id}
                      label={dp.block_label ?? "?"}
                      color={college.primary_color}
                      xPct={pos.xPct + offset.dx}
                      yPct={pos.yPct + offset.dy}
                      small
                      selected={selected?.dropPoint.id === dp.id}
                      onClick={() => chooseDropPoint(college, dp)}
                      title={`${college.name} ${dp.block_label}`}
                    />
                  );
                })}
            </div>
          );
        })}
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

function Pin({
  label,
  color,
  xPct,
  yPct,
  onClick,
  selected,
  small,
  title,
}: {
  label: string;
  color: string;
  xPct: number;
  yPct: number;
  onClick: () => void;
  selected?: boolean;
  small?: boolean;
  title: string;
}) {
  const size = small ? 30 : 40;
  return (
    <button
      onClick={onClick}
      title={title}
      aria-label={title}
      className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full flex items-center justify-center text-white font-bold shadow-md transition-transform hover:scale-110"
      style={{
        left: `${xPct}%`,
        top: `${yPct}%`,
        width: size,
        height: size,
        fontSize: small ? 12 : 15,
        backgroundColor: color,
        outline: selected ? "3px solid white" : undefined,
        boxShadow: selected ? `0 0 0 5px ${color}` : undefined,
      }}
    >
      {label}
    </button>
  );
}

function SelectedBadge() {
  return (
    <span className="text-xs font-semibold text-emerald-700 bg-emerald-100 px-2 py-0.5 rounded-full">Selected</span>
  );
}

function CampusIllustration() {
  return (
    <svg viewBox="0 0 400 300" className="absolute inset-0 h-full w-full" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0,220 C80,190 140,240 220,210 C300,180 360,220 400,200 L400,300 L0,300 Z" fill="#bbf7d0" opacity="0.6" />
      <path d="M-20,120 C60,150 120,90 220,110 C300,125 340,80 420,110" stroke="#86efac" strokeWidth="10" fill="none" opacity="0.5" strokeLinecap="round" />
      <circle cx="60" cy="70" r="26" fill="#86efac" opacity="0.5" />
      <circle cx="330" cy="60" r="20" fill="#86efac" opacity="0.4" />
      <circle cx="350" cy="230" r="30" fill="#86efac" opacity="0.4" />
    </svg>
  );
}
