import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";
import { ElMessage } from "element-plus";

import type { Resp } from "./types";

export class ApiError extends Error {
  readonly code: number;
  readonly httpStatus: number;

  constructor(msg: string, code: number, httpStatus: number) {
    super(msg);
    this.code = code;
    this.httpStatus = httpStatus;
  }
}

type GuardedConfig = InternalAxiosRequestConfig & {
  silent?: boolean;
  skipDuplicateGuard?: boolean;
  duplicateKey?: string;
};

let csrfToken = "";
let unauthorizedHandler: (() => void) | null = null;
const inflight = new Set<string>();

export function setCsrfToken(token: string): void {
  csrfToken = token;
}

export function getCsrfToken(): string {
  return csrfToken;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

function isMutating(method: string): boolean {
  return !["get", "head", "options"].includes(method);
}

function requestKey(config: GuardedConfig): string {
  const method = (config.method || "get").toLowerCase();
  const url = config.url || "";
  const params = JSON.stringify(config.params ?? {});
  const data =
    typeof config.data === "string"
      ? config.data
      : JSON.stringify(config.data ?? {});
  return `${method}|${url}|${params}|${data}`;
}

function releaseDuplicate(config?: GuardedConfig): void {
  if (config?.duplicateKey) {
    inflight.delete(config.duplicateKey);
    config.duplicateKey = undefined;
  }
}

function shouldSkipUnauthorized(url: string): boolean {
  return (
    url.includes("/api/auth/login") ||
    url.includes("/api/auth/status") ||
    url.includes("/api/auth/me")
  );
}

function notifyError(config: GuardedConfig | undefined, message: string): void {
  if (!config?.silent) {
    ElMessage.error(message);
  }
}

export const http = axios.create({
  withCredentials: true,
  timeout: 15000,
});

http.interceptors.request.use((config) => {
  const guarded = config as GuardedConfig;
  const method = (guarded.method || "get").toLowerCase();
  if (csrfToken && isMutating(method)) {
    guarded.headers.set("X-CSRF-Token", csrfToken);
  }
  if (isMutating(method) && !guarded.skipDuplicateGuard) {
    const key = requestKey(guarded);
    if (inflight.has(key)) {
      const error = new ApiError("请勿重复提交", 0, 0);
      notifyError(guarded, error.message);
      throw error;
    }
    inflight.add(key);
    guarded.duplicateKey = key;
  }
  return guarded;
});

http.interceptors.response.use(
  (response) => {
    releaseDuplicate(response.config as GuardedConfig);
    const body = response.data as Resp<unknown> | undefined;
    if (body && typeof body.code === "number" && body.code !== 0) {
      const error = new ApiError(
        body.msg || "请求失败",
        body.code,
        response.status,
      );
      notifyError(response.config as GuardedConfig, error.message);
      throw error;
    }
    return response;
  },
  (error: AxiosError<Resp<unknown>> | ApiError) => {
    if (error instanceof ApiError) {
      throw error;
    }
    const config = error.config as GuardedConfig | undefined;
    releaseDuplicate(config);
    const status = error.response?.status ?? 0;
    const body = error.response?.data;
    const msg = body?.msg || error.message || "网络错误";
    const code = body?.code ?? status;
    const url = config?.url || "";
    if (status === 401 && !shouldSkipUnauthorized(url)) {
      unauthorizedHandler?.();
    }
    notifyError(config, msg);
    throw new ApiError(msg, code, status);
  },
);
