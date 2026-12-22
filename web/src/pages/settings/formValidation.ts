import type { Rule } from "antd/es/form";
import type { FormInstance } from "antd";
import dayjs from "dayjs";
import type { Field, Kind } from "./settingsConfig";

export type FieldSchema = { required: boolean; hasDefault: boolean; type: string; allowNull: boolean; min_length?: number; max_length?: number; min_value?: number; max_value?: number; decimal_places?: number; pattern?: string };
export function fieldRules(field: Field, meta: FieldSchema | undefined, kind: Kind, form: FormInstance, allProjects: boolean): Rule[] {
  const required = field.type === "switch" ? false : field.key === "projects" && kind === "assignments" ? !allProjects : field.key === "sites" && kind === "assignments" ? false : !!(field.required || meta?.required || meta?.hasDefault);
  const rules: Rule[] = [{ required, ...(!field.type || field.type === "textarea" || field.type === "password" ? { whitespace: true } : {}), ...(field.type === "switch" ? { type: "boolean" as const } : field.type === "multi" ? { type: "array" as const } : {}), message: field.key === "projects" ? "Select at least one project" : `${field.label} is required` }];
  if (meta?.type === "email") rules.push({ type: "email", message: "Enter a valid email address" });
  if (meta?.type === "url") rules.push({ type: "url", message: "Enter a valid URL, including https://" });
  if (meta?.max_length) rules.push({ max: meta.max_length, message: `Use no more than ${meta.max_length} characters` });
  if (meta?.min_length) rules.push({ min: meta.min_length, message: `Use at least ${meta.min_length} characters` });
  if (meta?.pattern && field.key !== "username") rules.push({ pattern: new RegExp(meta.pattern), message: `Enter a valid ${field.label.toLowerCase()}` });
  if (meta?.type === "number") rules.push({ validator: (_, value) => {
    if (value === undefined || value === null || value === "") return Promise.resolve();
    const number = Number(value);
    return Number.isFinite(number) && (meta.min_value === undefined || number >= meta.min_value) && (meta.max_value === undefined || number <= meta.max_value)
      ? Promise.resolve() : Promise.reject(new Error(meta.min_value !== undefined && meta.max_value !== undefined ? `Enter a value from ${meta.min_value} to ${meta.max_value}` : "Enter a valid number"));
  } });
  if (field.key === "company_profile_url") rules.push({ validator: (_, value) => !value || value.startsWith("https://") ? Promise.resolve() : Promise.reject(new Error("Use an HTTPS URL")) });
  if (["valid_to", "end_date"].includes(field.key)) rules.push({ validator: (_, value) => {
    const start = form.getFieldValue(field.key === "valid_to" ? "valid_from" : "start_date");
    return !value || !start || !dayjs(value).isBefore(start, "day") ? Promise.resolve() : Promise.reject(new Error("End date must be on or after the start date"));
  } });
  if (["latitude", "longitude"].includes(field.key)) rules.push({ validator: () => {
    const lat = form.getFieldValue("latitude"), lng = form.getFieldValue("longitude");
    return (lat == null) === (lng == null) ? Promise.resolve() : Promise.reject(new Error("Provide both latitude and longitude"));
  } });
  return rules;
}
