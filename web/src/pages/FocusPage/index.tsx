import classNames from 'classnames';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MoonIcon, SunIcon } from '../../components/base/Icons';
import { FocusCard } from '../../components/business/FocusCard';
import { fetchFocus } from '../../services/api';
import { useAppStore } from '../../stores/useAppStore';
import { useFavoritesStore } from '../../stores/useFavoritesStore';
import type {
  FinFilterMode,
  FocusFilterMode,
  FocusSortMode,
  FocusStock,
} from '../../types/stock';
import { weekdayLabel } from '../../utils/format';
import reviewStyles from '../ReviewPage/index.module.less';
import styles from './index.module.less';

const FOCUS_THRESHOLD_PCT = 6;
const FOCUS_MIN_DAYS = 2;

function matchesFinFilter(stock: FocusStock, mode: FinFilterMode): boolean {
  if (mode === 'ALL') return true;
  const qs = stock.quarters || [];
  const latest = stock.latestQuarter;
  if (!latest) return false;
  if (mode === 'LATEST_GROWTH') return latest.status === 'growth';
  if (mode === 'NO_LATEST_LOSS') return latest.status !== 'loss';
  if (mode === 'ALL_PROFIT') return qs.length > 0 && qs.every((q) => q.status !== 'loss');
  return true;
}

function compareByPerformance(a: FocusStock, b: FocusStock): number {
  const rankOf = (s: FocusStock): number => {
    const status = s.latestQuarter?.status;
    if (status === 'growth') return 3;
    if (status === 'profit_down') return 2;
    if (status === 'loss') return 0;
    return 1;
  };

  const rankDiff = rankOf(b) - rankOf(a);
  if (rankDiff !== 0) return rankDiff;

  const aGrowth = (a.quarters || []).filter((q) => q.status === 'growth').length;
  const bGrowth = (b.quarters || []).filter((q) => q.status === 'growth').length;
  if (bGrowth !== aGrowth) return bGrowth - aGrowth;

  const aLoss = (a.quarters || []).filter((q) => q.status === 'loss').length;
  const bLoss = (b.quarters || []).filter((q) => q.status === 'loss').length;
  if (aLoss !== bLoss) return aLoss - bLoss;

  const aYoy = a.latestQuarter?.yoyPct ?? -1e9;
  const bYoy = b.latestQuarter?.yoyPct ?? -1e9;
  if (bYoy !== aYoy) return bYoy - aYoy;

  if (b.consecutiveDropDays !== a.consecutiveDropDays) {
    return b.consecutiveDropDays - a.consecutiveDropDays;
  }
  return a.pctChg - b.pctChg || a.code.localeCompare(b.code);
}

const SORT_LABELS: Record<FocusSortMode, string> = {
  PERF: '业绩 ↓',
  STREAK: '连跌 ↓',
  DROP: '跌幅 ↓',
};

const NEXT_SORT: Record<FocusSortMode, FocusSortMode> = {
  PERF: 'STREAK',
  STREAK: 'DROP',
  DROP: 'PERF',
};

export function FocusPage() {
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const jumpToReviewDate = useAppStore((s) => s.jumpToReviewDate);

  const favoriteCodeSet = useFavoritesStore((s) => s.codeSet);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);

  const [tradingDates, setTradingDates] = useState<string[]>([]);
  const [dayCounts, setDayCounts] = useState<Record<string, number | null>>({});
  const [latestDate, setLatestDate] = useState('');
  const [selectedDate, setSelectedDate] = useState('');
  const [stocks, setStocks] = useState<FocusStock[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');

  const [filterMode, setFilterMode] = useState<FocusFilterMode>('ALL');
  const [finFilter, setFinFilter] = useState<FinFilterMode>('ALL');
  const [sortMode, setSortMode] = useState<FocusSortMode>('PERF');
  const [searchQuery, setSearchQuery] = useState('');

  // Cache only finalized historical dates in-session; latestDate is always fetched fresh
  const histCacheRef = useRef<Map<string, FocusStock[]>>(new Map());

  const loadFocusDay = useCallback(
    async (targetDate?: string, includeDates = false) => {
      const isHistHit =
        !includeDates &&
        Boolean(targetDate) &&
        Boolean(latestDate) &&
        targetDate !== latestDate &&
        histCacheRef.current.has(targetDate as string);

      if (isHistHit && targetDate) {
        setSelectedDate(targetDate);
        setStocks(histCacheRef.current.get(targetDate) || []);
        setErrorMsg('');
        setLoading(false);
        return;
      }

      if (targetDate) setSelectedDate(targetDate);
      setLoading(true);
      setErrorMsg('');
      try {
        const data = await fetchFocus({
          date: targetDate,
          threshold: FOCUS_THRESHOLD_PCT,
          minDays: FOCUS_MIN_DAYS,
          includeDates,
        });
        if (includeDates) {
          setTradingDates(data.tradingDates || []);
          setDayCounts(data.dayCounts || {});
        }
        const resolvedLatest = data.latestDate || latestDate;
        if (data.latestDate) setLatestDate(data.latestDate);
        const resolvedDate = data.date || targetDate || '';
        setSelectedDate(resolvedDate);
        const nextStocks = data.stocks || [];
        setStocks(nextStocks);
        if (resolvedDate) {
          setDayCounts((prev) => ({ ...prev, [resolvedDate]: nextStocks.length }));
        }

        if (data.date && resolvedLatest && data.date < resolvedLatest) {
          histCacheRef.current.set(data.date, nextStocks);
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : '加载失败';
        setErrorMsg(`加载失败（${msg}）`);
        setStocks([]);
      } finally {
        setLoading(false);
      }
    },
    [latestDate],
  );

  useEffect(() => {
    void loadFocusDay(undefined, true);
    // Initial load when entering FocusPage
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const dateIdx = tradingDates.indexOf(selectedDate);
  const stepDate = (delta: number) => {
    const next = dateIdx + delta;
    if (next >= 0 && next < tradingDates.length) {
      void loadFocusDay(tradingDates[next], false);
    }
  };

  const noRiskCount = useMemo(
    () => stocks.filter((s) => (s.riskNotices || []).length === 0).length,
    [stocks],
  );

  const filteredStocks = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = stocks.filter((s) => {
      if (filterMode === 'NO_RISK' && (s.riskNotices || []).length > 0) return false;
      if (!matchesFinFilter(s, finFilter)) return false;
      if (q && !s.code.includes(q) && !s.name.toLowerCase().includes(q)) return false;
      return true;
    });

    return list.slice().sort((a, b) => {
      if (sortMode === 'STREAK') {
        return b.consecutiveDropDays - a.consecutiveDropDays || a.pctChg - b.pctChg;
      }
      if (sortMode === 'DROP') {
        return a.pctChg - b.pctChg || a.code.localeCompare(b.code);
      }
      return compareByPerformance(a, b);
    });
  }, [stocks, filterMode, finFilter, sortMode, searchQuery]);

  return (
    <div>
      <div className="topbar">
        <div className="header-row">
          <div className={classNames('page-title', styles.titleWrap)}>
            <span>重点关注</span>
            <span className={classNames(styles.countPill, 'num')}>{stocks.length}</span>
          </div>
          <div className="header-actions">
            <button
              type="button"
              className="icon-btn"
              onClick={toggleTheme}
              aria-label="切换深浅色"
            >
              {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
            </button>
          </div>
        </div>

        <div className={reviewStyles.dateRow}>
          <button
            type="button"
            className={reviewStyles.stepBtn}
            disabled={dateIdx < 0 || dateIdx >= tradingDates.length - 1}
            onClick={() => stepDate(1)}
            aria-label="上一交易日"
          >
            &lsaquo;
          </button>
          <label className={classNames('select-pill', reviewStyles.datePill)} aria-label="选择交易日">
            <select
              value={selectedDate}
              onChange={(e) => void loadFocusDay(e.target.value, false)}
            >
              {tradingDates.map((d) => {
                const cnt = dayCounts[d];
                const label =
                  cnt !== undefined && cnt !== null
                    ? `${d.slice(5)} ${weekdayLabel(d)} · ${cnt}只 (${d.slice(0, 4)})`
                    : `${d.slice(5)} ${weekdayLabel(d)} (${d.slice(0, 4)})`;
                return (
                  <option key={d} value={d}>
                    {label}
                  </option>
                );
              })}
            </select>
          </label>
          {tradingDates.length > 0 && selectedDate && selectedDate !== tradingDates[0] && (
            <button
              type="button"
              className={reviewStyles.latestBtn}
              onClick={() => void loadFocusDay(tradingDates[0], false)}
            >
              最新
            </button>
          )}
          <button
            type="button"
            className={reviewStyles.stepBtn}
            disabled={dateIdx <= 0}
            onClick={() => stepDate(-1)}
            aria-label="下一交易日"
          >
            &rsaquo;
          </button>
        </div>
      </div>

      <div className={styles.controls}>
        <div className={styles.chips}>
          <button
            type="button"
            className={classNames(styles.chip, filterMode === 'ALL' && styles.chipActive)}
            onClick={() => setFilterMode('ALL')}
          >
            全部 <span className={styles.chipCount}>{stocks.length}</span>
          </button>
          <button
            type="button"
            className={classNames(styles.chip, filterMode === 'NO_RISK' && styles.chipActive)}
            onClick={() => setFilterMode('NO_RISK')}
          >
            无雷 <span className={styles.chipCount}>{noRiskCount}</span>
          </button>
        </div>

        <div className={styles.toolRow}>
          <input
            className="search-box"
            type="search"
            placeholder="搜索代码或名称"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <label className={classNames('select-pill', styles.finSelect)} aria-label="业绩辅助筛选">
            <select
              value={finFilter}
              onChange={(e) => setFinFilter(e.target.value as FinFilterMode)}
            >
              <option value="ALL">全部业绩</option>
              <option value="LATEST_GROWTH">最新盈增</option>
              <option value="ALL_PROFIT">近4季盈利</option>
              <option value="NO_LATEST_LOSS">排除亏损</option>
            </select>
          </label>
          <button
            type="button"
            className="sort-btn"
            onClick={() => setSortMode((m) => NEXT_SORT[m])}
          >
            {SORT_LABELS[sortMode]}
          </button>
        </div>
      </div>

      <div className="stock-list">
        {loading ? (
          [1, 2, 3, 4].map((n) => (
            <div key={n} className="skel-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div className="skel-line" style={{ width: '42%', height: 15 }} />
                <div className="skel-line" style={{ width: '22%', height: 18 }} />
              </div>
              <div className="skel-line" style={{ width: '76%' }} />
            </div>
          ))
        ) : errorMsg ? (
          <div className="empty-state">{errorMsg}</div>
        ) : filteredStocks.length === 0 ? (
          <div className="empty-state">
            {stocks.length === 0
              ? `当日无连续 ≥ ${FOCUS_MIN_DAYS} 天跌幅 > ${FOCUS_THRESHOLD_PCT}% 的重点关注个股`
              : '当前筛选条件下无匹配个股'}
          </div>
        ) : (
          filteredStocks.map((stock) => (
            <FocusCard
              key={`${selectedDate}-${stock.code}`}
              stock={stock}
              asOfDate={selectedDate}
              isFavorite={favoriteCodeSet.has(stock.code)}
              onToggleFavorite={(s) => void toggleFavorite(s, selectedDate)}
              onJumpDate={jumpToReviewDate}
            />
          ))
        )}
      </div>

      {!loading && filteredStocks.length > 0 && (
        <div className="list-footer">
          已显示 {filteredStocks.length} / {stocks.length} 只 · 连续 ≥ {FOCUS_MIN_DAYS} 天跌幅 &gt; {FOCUS_THRESHOLD_PCT}% · 按业绩优先排序
        </div>
      )}
    </div>
  );
}
