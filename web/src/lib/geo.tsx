import { Tag } from "antd";
import { EnvironmentOutlined } from "@ant-design/icons";

/** Phone / browser GPS (6 dp). Never throws: no permission / no HTTPS → {} (server records "denied"). */
export function position(): Promise<{ lat?: string; lng?: string }> {
  return new Promise((res) => {
    if (!("geolocation" in navigator) || !window.isSecureContext) return res({});
    navigator.geolocation.getCurrentPosition((p) => res({ lat: p.coords.latitude.toFixed(6), lng: p.coords.longitude.toFixed(6) }), () => res({}),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 });
  });
}

const LOC: Record<string, [string, string]> = { ok: ["green", "Inside site"], outside: ["orange", "Outside boundary"], denied: ["orange", "Location denied"], not_checked: ["default", "GPS recorded"] };
export const mapUrl = (lat: any, lng: any) => `https://www.google.com/maps?q=${lat},${lng}`;

/** Location tag; with GPS it opens Google Maps at the spot (phone: maps app). */
export function GeoTag({ loc, dist, lat, lng }: { loc?: string; dist?: number | null; lat?: any; lng?: any }) {
  if (!loc) return <span className="muted">—</span>;
  const gps = lat && lng;
  const t = <Tag color={LOC[loc]?.[0]} icon={gps ? <EnvironmentOutlined /> : undefined} style={gps ? { cursor: "pointer" } : undefined}>
    {loc === "not_checked" && !gps ? "No GPS" : LOC[loc]?.[1] ?? loc}{dist !== null && dist !== undefined ? ` · ${dist} m` : ""}</Tag>;
  return gps ? <a href={mapUrl(lat, lng)} target="_blank" rel="noreferrer" title={`Open on map (${lat}, ${lng})`}>{t}</a> : t;
}
