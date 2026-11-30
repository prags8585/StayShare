import { useEffect } from "react";
import { CircleMarker, MapContainer, Popup, TileLayer, useMap } from "react-leaflet";
import { Link } from "react-router-dom";
import "leaflet/dist/leaflet.css";

import type { PropertySummary } from "../api";

const CITY_COORDINATES: Record<string, [number, number]> = {
  "San Jose": [37.3382, -121.8863],
  "San Francisco": [37.7749, -122.4194],
  Oakland: [37.8044, -122.2712],
  "Santa Cruz": [36.9741, -122.0308],
  "Los Angeles": [34.0522, -118.2437],
  "San Diego": [32.7157, -117.1611],
};

function RecenterMap({ center }: { center: [number, number] }) {
  const map = useMap();

  useEffect(() => {
    map.setView(center, 11);
  }, [center, map]);

  return null;
}

interface PropertyMapProps {
  city?: string;
  properties: PropertySummary[];
}

export default function PropertyMap({
  city,
  properties,
}: PropertyMapProps) {
  const center = CITY_COORDINATES[city ?? ""] ?? [37.3382, -121.8863];

  return (
    <div className="property-map-card">
      <MapContainer
        center={center}
        zoom={11}
        scrollWheelZoom
        className="property-map"
      >
        <RecenterMap center={center} />

        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {properties.map((property) => {
          if (
            property.latitude == null ||
            property.longitude == null
          ) {
            return null;
          }

          return (
            <CircleMarker
              key={property.property_id}
              center={[property.latitude, property.longitude]}
              radius={9}
              pathOptions={{
                color: "#c83250",
                fillColor: "#e2556e",
                fillOpacity: 0.9,
                weight: 3,
              }}
            >
              <Popup>
                <div className="min-w-[170px]">
                  <p className="font-semibold">{property.title}</p>

                  <p className="mt-1 text-sm text-slate-600">
                    {property.neighborhood
                      ? `${property.neighborhood}, `
                      : ""}
                    {property.city}
                  </p>

                  <p className="mt-2 font-semibold">
                    ${property.nightly_price.toFixed(2)} / night
                  </p>

                  <Link
                    to={`/properties/${property.property_id}`}
                    className="mt-2 inline-block text-sm font-semibold text-brand-600"
                  >
                    View stay →
                  </Link>
                </div>
              </Popup>
            </CircleMarker>
          );
        })}
      </MapContainer>
    </div>
  );
}