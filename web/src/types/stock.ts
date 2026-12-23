export type QuarterStatus = 'growth' | 'profit_down' | 'loss';

export interface QuarterRecord {
  reportDate: string;
  period: string;
  noticeDate?: string;
  netProfit?: number;
  netProfitText: string;
  yoyPct: number | null;
  status: QuarterStatus;
  dot?: string;
}

export interface CumulativeReport {
  reportDate?: string;
  period: string;
  noticeDate?: string;
  netProfit?: number;
  netProfitText: string;
  yoyPct: number | null;
  status: QuarterStatus;
  isAnnual?: boolean;
}

export interface RiskNotice {
  category: string;
  level: 'high' | 'clarify' | string;
  date: string;
  title: string;
  excerpt?: string;
  url?: string;
  artCode?: string;
}

export interface StockRecord {
  code: string;
  name: string;
  exchange: 'SH' | 'SZ' | string;
  close: number;
  preClose?: number;
  pctChg: number;
  consecutiveDropDays: number;
  isOneLineLimitDown: boolean;
  quarters?: QuarterRecord[];
  latestQuarter?: QuarterRecord | null;
  latestCumulative?: CumulativeReport | null;
  riskNotices?: RiskNotice[];
}

export interface FavoriteSnapshot {
  close?: number;
  pctChg?: number;
  consecutiveDropDays?: number;
  isOneLineLimitDown?: boolean;
}

export interface LiveQuote {
  price: number;
  preClose?: number;
  pctChg: number;
  quoteTime?: string;
  sinceAddedPct?: number;
}

export interface FavoriteItem {
  code: string;
  exchange: 'SH' | 'SZ' | string;
  name: string;
  addedDate?: string;
  addedAt?: string;
  updatedAt?: string;
  snapshot?: FavoriteSnapshot | null;
  liveQuote?: LiveQuote | null;
  note?: string;
  quarters?: QuarterRecord[];
  latestQuarter?: QuarterRecord | null;
  latestCumulative?: CumulativeReport | null;
  riskNotices?: RiskNotice[];
}

export interface ManifestResponse {
  schemaVersion?: number;
  dropThresholdPct?: number;
  defaultThresholdPct?: number;
  minThresholdPct?: number;
  activeThresholdPct?: number;
  latestDate?: string;
  windowStartDate?: string;
  tradingDates: string[];
  dayCounts: Record<string, number>;
}

export interface DayResponse {
  date: string;
  thresholdPct: number;
  total: number;
  consecutiveCount: number;
  oneLineCount: number;
  riskCount: number;
  stocks: StockRecord[];
}

export interface FavoritesListResponse {
  asOfDate: string;
  total: number;
  items: FavoriteItem[];
}

export interface NoticeDetailResponse {
  artCode: string;
  title: string;
  noticeDate: string;
  stockName: string;
  paragraphs: string[];
  pdfUrl?: string;
  pageCount?: number;
  truncated?: boolean;
  error?: string;
}

export interface FocusDropEvent {
  date: string;
  pctChg: number;
  close: number;
  isOneLineLimitDown: boolean;
}

export interface FocusStock extends StockRecord {
  dropEvents?: FocusDropEvent[];
}

export interface FocusResponse {
  date: string;
  latestDate: string;
  thresholdPct: number;
  minConsecutiveDays: number;
  total: number;
  stocks: FocusStock[];
  tradingDates?: string[];
  dayCounts?: Record<string, number | null>;
}

export type AppTab = 'review' | 'focus' | 'favorites';
export type ThemeMode = 'light' | 'dark';
export type ReviewFilterMode = 'ALL' | 'FAV' | 'STREAK' | 'LIMIT' | 'NO_LIMIT' | 'NO_RISK' | 'HAS_RISK';
export type FocusFilterMode = 'ALL' | 'NO_RISK';
export type FinFilterMode = 'ALL' | 'LATEST_GROWTH' | 'ALL_PROFIT' | 'NO_LATEST_LOSS';
export type ReviewSortMode = 'DROP' | 'STREAK';
export type FocusSortMode = 'PERF' | 'STREAK' | 'DROP';
export type FavoriteSortMode = 'ADDED' | 'LIVE_PCT' | 'CODE';
