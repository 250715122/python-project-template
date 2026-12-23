import type { components } from "./openapi";

type Schemas = components["schemas"];

export type Role = "user" | "admin";

export interface Resp<T> {
  code: number;
  msg: string;
  data: T;
  request_id: string;
}

export type UserOut = Omit<Schemas["UserOut"], "role"> & { role: Role };
export type LoginResult = Omit<Schemas["LoginResult"], "user"> & {
  user: UserOut;
};
export type AuthStatus = Schemas["AuthStatus"];
export type SiteInfo = Schemas["SiteInfo"];
export type CapabilityStatus = Schemas["CapabilityStatus"];
export type OverviewOut = Schemas["OverviewOut"];
export type LoginLog = Schemas["LoginLogOut"];
export type OperationLog = Schemas["OperationLogOut"];
export type DataChangeLog = Schemas["DataChangeLogOut"];
export type AuditDailySummary = Schemas["AuditDailySummaryOut"];
export type LlmCallLog = Schemas["CallLogOut"];
export type LlmCallLogDetail = Schemas["CallLogDetail"];
export type LlmUsageDaily = Schemas["UsageDailyOut"];
export type AnalyticsStatus = Schemas["AnalyticsStatus"];
export type AnalyticsPing = Schemas["AnalyticsPing"];

export type ConfigItem = Omit<Schemas["ConfigItem"], "choices"> & {
  choices: string[];
};
export type BootstrapConfigItem = Schemas["BootstrapConfigItem"];
export type ConfigHistoryItem = Schemas["ConfigHistoryItem"];
export type ConfigSnapshot = Schemas["ConfigSnapshotOut"];

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface LlmEndpoint {
  base_url: string;
  api_key: string;
  api_key_mask: string;
  model: string;
  enabled: boolean;
  tested: boolean;
  connect_timeout: number;
  first_token_timeout: number;
  read_timeout: number;
}

export interface LlmConfig {
  mode: "auto" | "primary" | "fallback";
  fail_threshold: number;
  open_seconds: number;
  allow_insecure_url: boolean;
  last_good_available?: boolean;
  primary: LlmEndpoint;
  fallback: LlmEndpoint;
}

export interface LlmStatus {
  mode: string;
  circuit: { state: string; fails: number; remain_s: number };
  primary_ready: boolean;
  fallback_ready: boolean;
  primary_model: string;
  fallback_model: string;
}
