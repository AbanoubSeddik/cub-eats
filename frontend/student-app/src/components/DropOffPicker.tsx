import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { College, DropPoint } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";
import { Badge, Card } from "./ui";

// The list-only half of LocationPickerScreen's picker, reused inside
// checkout's "change drop-off" Sheet (no map here — a full Leaflet map
// inside a bottom sheet would be heavy for what's meant to be a quick
// inline edit). Deliberately a small duplicate of that screen's list
// rendering rather than an extraction shared between the two: the
// location picker just went through its own verified visual slice, and
// this keeps that screen untouched rather than risking it for a second
// caller with a different container.
export function DropOffPicker({ onSelected }: { onSelected: () => void }) {
  const [colleges, setColleges] = useState<College[] | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const { selected, select } = useDeliveryLocation();

  useEffect(() => {
    api.listColleges().then(setColleges).catch(() => {});
  }, []);

  const choose = (college: College, dropPoint: DropPoint) => {
    select(college, dropPoint);
    onSelected();
  };

  const handleTap = (college: College) => {
    if (college.drop_points.length === 1) {
      choose(college, college.drop_points[0]);
    } else {
      setExpandedId((current) => (current === college.id ? null : college.id));
    }
  };

  if (!colleges) return <p className="text-sm text-navy/40 py-6 text-center">Loading…</p>;

  return (
    <div className="space-y-sm max-h-[60vh] overflow-y-auto">
      {colleges.map((college) => {
        const isMultiPoint = college.drop_points.length > 1;
        const isExpanded = expandedId === college.id;

        return (
          <Card key={college.id} padded={false} className="overflow-hidden">
            <button
              onClick={() => handleTap(college)}
              className="w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-light-grey transition-colors duration-150"
            >
              <span
                className="h-8 w-8 rounded-full flex items-center justify-center text-white text-sm font-bold shrink-0"
                style={{ backgroundColor: college.primary_color }}
              >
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
                      onClick={() => choose(college, dp)}
                      className={`px-3 py-1.5 rounded-full text-sm font-medium border transition-colors duration-150 ${
                        isSelected ? "text-white border-transparent" : "text-navy/70 border-navy/20 hover:border-navy/40"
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
  );
}
