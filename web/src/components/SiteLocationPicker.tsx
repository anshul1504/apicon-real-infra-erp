import { useState } from "react";
import { App, Button, Input, Space, Typography } from "antd";
import { AimOutlined, EnvironmentOutlined, LinkOutlined } from "@ant-design/icons";
import type { FormInstance } from "antd";
import { mapUrl, parseLatLng } from "../lib/geo";

/** Site location without typing coordinates: "Use my current location" (stand at the site) or paste a Google Maps link. */
export default function SiteLocationPicker({ form, latKey = "latitude", lngKey = "longitude" }: { form: FormInstance; latKey?: string; lngKey?: string }) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false), [link, setLink] = useState("");
  const lat = form.getFieldValue(latKey), lng = form.getFieldValue(lngKey);
  const set = (a: string, b: string) => { form.setFieldsValue({ [latKey]: a, [lngKey]: b }); form.validateFields([latKey, lngKey]).catch(() => {}); };
  const here = () => {
    if (!("geolocation" in navigator) || !window.isSecureContext) return message.error("Location needs the HTTPS site and location permission");
    setBusy(true);
    navigator.geolocation.getCurrentPosition((p) => { set(p.coords.latitude.toFixed(6), p.coords.longitude.toFixed(6)); setBusy(false); message.success(`Location set (±${Math.round(p.coords.accuracy)} m)`); },
      () => { setBusy(false); message.error("Location permission denied — allow location for this site in the browser"); }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
  };
  const paste = (v: string) => { setLink(v); const r = parseLatLng(v); if (r) { set(r[0], r[1]); message.success("Location read from the link"); setLink(""); } };
  return (
    <div className="site-loc-picker">
      <Space wrap>
        <Button icon={<AimOutlined />} loading={busy} onClick={here}>Use my current location</Button>
        <Input allowClear prefix={<LinkOutlined />} placeholder="or paste Google Maps link / 19.0760, 72.8774" value={link} onChange={(e) => paste(e.target.value)} style={{ width: 330 }} />
        {lat && lng && <a href={mapUrl(lat, lng)} target="_blank" rel="noreferrer"><EnvironmentOutlined /> View on map</a>}
      </Space>
      <Typography.Text type="secondary" style={{ display: "block", fontSize: 12, marginTop: 4 }}>
        Standing at the site? Tap "Use my current location". Otherwise open the site in Google Maps, long-press the spot, copy the link and paste it here.
      </Typography.Text>
    </div>
  );
}
