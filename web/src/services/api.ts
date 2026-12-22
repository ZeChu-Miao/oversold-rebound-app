import type {
  DayResponse,
  FavoriteItem,
  FavoriteSnapshot,
  FavoritesListResponse,
  FocusResponse,
  ManifestResponse,
  NoticeDetailResponse,
} from '../types/stock';

function getAccessToken(): string {
  return new URLSearchParams(window.location.search).get('token') || '';
}

export function buildApiUrl(path: string): string {
  const token = getAccessToken();
  if (!token) return path;
  const sep = path.includes('?') ? '&' : '?';
  return `${path}${sep}token=${encodeURIComponent(token)}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(buildApiUrl(path), init);
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    // Non-JSON body
  }
  if (!res.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data && typeof data.detail === 'string'
        ? data.detail
        : `HTTP ${res.status}`;
    throw new Error(detail);
  }
  return data as T;
}

export function fetchManifest(threshold: number): Promise<ManifestResponse> {
  return requestJson<ManifestResponse>(`/api/manifest?threshold=${encodeURIComponent(threshold)}`);
}

export function fetchDay(dateStr: string, threshold: number): Promise<DayResponse> {
  return requestJson<DayResponse>(`/api/days/${encodeURIComponent(dateStr)}?threshold=${encodeURIComponent(threshold)}`);
}

export function fetchFocus(options: {
  date?: string;
  threshold?: number;
  minDays?: number;
  includeDates?: boolean;
} = {}): Promise<FocusResponse> {
  const query = new URLSearchParams();
  if (options.date) query.set('date', options.date);
  if (options.threshold !== undefined) query.set('threshold', String(options.threshold));
  if (options.minDays !== undefined) query.set('min_days', String(options.minDays));
  if (options.includeDates) query.set('include_dates', 'true');
  const qs = query.toString();
  return requestJson<FocusResponse>(qs ? `/api/focus?${qs}` : '/api/focus');
}

export function triggerTodaySnapshot(): Promise<{ tradeDate?: string }> {
  return requestJson<{ tradeDate?: string }>('/api/trigger-today?push=false&ignore_date_mismatch=true', {
    method: 'POST',
  });
}

export function fetchNoticeDetail(artCode: string, code: string): Promise<NoticeDetailResponse> {
  return requestJson<NoticeDetailResponse>(
    `/api/notices/${encodeURIComponent(artCode)}?code=${encodeURIComponent(code)}`,
  );
}

export function fetchFavorites(includeDetails: boolean): Promise<FavoritesListResponse> {
  return requestJson<FavoritesListResponse>(
    `/api/favorites?include_details=${includeDetails ? 'true' : 'false'}`,
  );
}

export interface UpsertFavoriteParams {
  code: string;
  name: string;
  exchange?: string;
  addedDate?: string;
  snapshot?: FavoriteSnapshot;
}

export function upsertFavoriteApi(
  payload: UpsertFavoriteParams,
): Promise<{ status: string; item: FavoriteItem; total: number }> {
  return requestJson('/api/favorites', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function updateFavoriteNoteApi(
  code: string,
  note: string,
): Promise<{ status: string; item: FavoriteItem }> {
  return requestJson(`/api/favorites/${encodeURIComponent(code)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note }),
  });
}

export function deleteFavoriteApi(
  code: string,
): Promise<{ status: string; code: string; deleted: boolean; total: number }> {
  return requestJson(`/api/favorites/${encodeURIComponent(code)}`, {
    method: 'DELETE',
  });
}
