import classNames from 'classnames';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MoonIcon, SunIcon } from '../../components/base/Icons';
import { StockCard } from '../../components/business/StockCard';
import { fetchDay, fetchManifest, triggerTodaySnapshot } from '../../services/api';
import { useAppStore } from '../../stores/useAppStore';
import { useFavoritesStore } from '../../stores/useFavoritesStore';
import type {
  FinFilterMode,
  ReviewFilterMode,
  ReviewSortMode,
  StockRecord,
} from '../../types/stock';
import { weekdayLabel } from '../../utils/format';
import styles from './index.module.less';

const PRESET_THRESHOLDS = ['5', '6', '7', '8', '9'];

function readInitialThreshold(): number {
  const urlVal = Number(new URLSearchParams(window.location.search).get('threshold'));
  if (Number.isFinite(urlVal) && urlVal >= 5 && urlVal <= 20) return urlVal;
  return 7;
}

function matchesFinFilter(stock: StockRecord, mode: FinFilterMode): boolean {
  if (mode === 'ALL') return true;
  const qs = stock.quarters || [];
  const latest = stock.latestQuarter;
  if (!latest) return false;
  if (mode === 'LATEST_GROWTH') return latest.status === 'growth';
  if (mode === 'NO_LATEST_LOSS') return latest.status !== 'loss';
  if (mode === 'ALL_PROFIT') return qs.length > 0 && qs.every((q) => q.status !== 'loss');
  return true;
}

export function ReviewPage() {
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const showToast = useAppStore((s) => s.showToast);
  const pendingReviewDate = useAppStore((s) => s.pendingReviewDate);
  const clearPendingReviewDate = useAppStore((s) => s.clearPendingReviewDate);

  const favoriteCodeSet = useFavoritesStore((s) => s.codeSet);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);

  const [tradingDates, setTradingDates] = useState<string[]>([]);
  const [dayCounts, setDayCounts] = useState<Record<string, number>>({});
  const [selectedDate, setSelectedDate] = useState('');
  const [stocks, setStocks] = useState<StockRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [refreshing, setRefreshing] = useState(false);

  const [defaultThresholdPct, setDefaultThresholdPct] = useState(7);
  const [minThresholdPct, setMinThresholdPct] = useState(5);
  const [activeThresholdPct, setActiveThresholdPct] = useState<number>(readInitialThreshold);

  const [filterMode, setFilterMode] = useState<ReviewFilterMode>('ALL');
  const [finFilter, setFinFilter] = useState<FinFilterMode>('ALL');
  const [sortMode, setSortMode] = useState<ReviewSortMode>('DROP');
  const [searchQuery, setSearchQuery] = useState('');
  const [chipFadeRight, setChipFadeRight] = useState(false);

  const chipRowRef = useRef<HTMLDivElement | null>(null);
  const selectedDateRef = useRef('');
  selectedDateRef.current = selectedDate;

  const updateChipFade = useCallback(() => {
    const el = chipRowRef.current;
    if (!el) return;
    setChipFadeRight(el.scrollWidth - el.clientWidth - el.scrollLeft > 4);
  }, []);

  const loadDayData = useCallback(async (dateStr: string, threshold: number) => {
    setSelectedDate(dateStr);
    setLoading(true);
    setErrorMsg('');
    try {
      const data = await fetchDay(dateStr, threshold);
      setStocks(data.stocks || []);
    } catch {
      setStocks([]);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadManifestData = useCallback(
    async (threshold: number, keepDate: boolean) => {
      setLoading(true);
      setErrorMsg('');
      try {
        const data = await fetchManifest(threshold);
        const defPct = Number(data.defaultThresholdPct ?? 7);
        const minPct = Number(data.minThresholdPct ?? 5);
        const actPct = Number(data.activeThresholdPct ?? defPct);
        setDefaultThresholdPct(defPct);
        setMinThresholdPct(minPct);
        setActiveThresholdPct(actPct);

        const dates = data.tradingDates || [];
        setTradingDates(dates);
        setDayCounts(data.dayCounts || {});

        if (dates.length === 0) {
          setSelectedDate('');
          setStocks([]);
          setLoading(false);
          return;
        }

        const urlDate = new URLSearchParams(window.location.search).get('date');
        let targetDate = dates[0];
        if (keepDate && selectedDateRef.current && dates.includes(selectedDateRef.current)) {
          targetDate = selectedDateRef.current;
        } else if (!keepDate && urlDate && dates.includes(urlDate)) {
          targetDate = urlDate;
        }
        await loadDayData(targetDate, actPct);
      } catch (err) {
        const msg = err instanceof Error ? err.message : '加载失败';
        setErrorMsg(`加载失败（${msg}）`);
        setLoading(false);
      }
    },
    [loadDayData],
  );

  useEffect(() => {
    void loadManifestData(activeThresholdPct, false);
    // Initial load only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!pendingReviewDate) return;
    if (tradingDates.length === 0) return;
    if (tradingDates.includes(pendingReviewDate)) {
      void loadDayData(pendingReviewDate, activeThresholdPct);
    } else {
      showToast(`${pendingReviewDate} 不在当前近1年历史窗口内`);
    }
    clearPendingReviewDate();
  }, [
    pendingReviewDate,
    tradingDates,
    activeThresholdPct,
    loadDayData,
    showToast,
    clearPendingReviewDate,
  ]);

  useEffect(() => {
    updateChipFade();
    window.addEventListener('resize', updateChipFade);
    return () => window.removeEventListener('resize', updateChipFade);
  }, [updateChipFade, stocks, favoriteCodeSet]);

  const handleThresholdChange = async (value: string) => {
    let nextVal = activeThresholdPct;
    if (value === 'custom') {
      const input = window.prompt(
        `输入临时筛选跌幅阈值（%），范围 ${minThresholdPct} ~ 20：`,
        String(activeThresholdPct),
      );
      if (input === null) return;
      const parsed = Number(input.trim());
      if (!Number.isFinite(parsed) || parsed < minThresholdPct || parsed > 20) {
        showToast(`请输入 ${minThresholdPct} ~ 20 之间的数字`);
        return;
      }
      nextVal = Math.round(parsed * 100) / 100;
    } else {
      nextVal = Number(value);
    }
    setActiveThresholdPct(nextVal);
    await loadManifestData(nextVal, true);
  };

  const handleTriggerToday = async () => {
    setRefreshing(true);
    try {
      const res = await triggerTodaySnapshot();
      await loadManifestData(activeThresholdPct, false);
      showToast(`已更新 ${res.tradeDate || ''}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '拉取失败';
      showToast(`刷新失败：${msg}`);
    } finally {
      setRefreshing(false);
    }
  };

  const dateIdx = tradingDates.indexOf(selectedDate);
  const stepDate = (delta: number) => {
    const next = dateIdx + delta;
    if (next >= 0 && next < tradingDates.length) {
      void loadDayData(tradingDates[next], activeThresholdPct);
    }
  };

  const chipCounts = useMemo(() => {
    const total = stocks.length;
    const fav = stocks.filter((s) => favoriteCodeSet.has(s.code)).length;
    const streak = stocks.filter((s) => s.consecutiveDropDays >= 2).length;
    const limit = stocks.filter((s) => s.isOneLineLimitDown).length;
    const risk = stocks.filter((s) => (s.riskNotices || []).length > 0).length;
    return {
      ALL: total,
      FAV: fav,
      STREAK: streak,
      LIMIT: limit,
      NO_LIMIT: total - limit,
      NO_RISK: total - risk,
      HAS_RISK: risk,
    };
  }, [stocks, favoriteCodeSet]);

  const filteredStocks = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = stocks.filter((s) => {
      const hasRisk = (s.riskNotices || []).length > 0;
      if (filterMode === 'FAV' && !favoriteCodeSet.has(s.code)) return false;
      if (filterMode === 'STREAK' && s.consecutiveDropDays < 2) return false;
      if (filterMode === 'LIMIT' && !s.isOneLineLimitDown) return false;
      if (filterMode === 'NO_LIMIT' && s.isOneLineLimitDown) return false;
      if (filterMode === 'NO_RISK' && hasRisk) return false;
      if (filterMode === 'HAS_RISK' && !hasRisk) return false;
      if (!matchesFinFilter(s, finFilter)) return false;
      if (q && !s.code.includes(q) && !s.name.toLowerCase().includes(q)) return false;
      return true;
    });
    return list.slice().sort((a, b) => {
      if (sortMode === 'STREAK') {
        return b.consecutiveDropDays - a.consecutiveDropDays || a.pctChg - b.pctChg;
      }
      return a.pctChg - b.pctChg || a.code.localeCompare(b.code);
    });
  }, [stocks, filterMode, finFilter, sortMode, searchQuery, favoriteCodeSet]);

  const bannerNotes: string[] = [];
  if (tradingDates.length > 0 && selectedDate && selectedDate !== tradingDates[0]) {
    bannerNotes.push(`历史复盘 ${selectedDate} ${weekdayLabel(selectedDate)}`);
  }
  if (activeThresholdPct !== defaultThresholdPct) {
    bannerNotes.push(`临时筛选 >${activeThresholdPct}%（不影响每日 14:30 尾盘精选推送）`);
  }

  const thresholdStr = String(activeThresholdPct);
  const isCustomThreshold = !PRESET_THRESHOLDS.includes(thresholdStr);

  const chipItems: Array<{ key: ReviewFilterMode; label: string }> = [
    { key: 'ALL', label: '全部' },
    { key: 'FAV', label: '收藏' },
    { key: 'STREAK', label: '连跌' },
    { key: 'LIMIT', label: '一字' },
    { key: 'NO_LIMIT', label: '非一字' },
    { key: 'NO_RISK', label: '无雷' },
    { key: 'HAS_RISK', label: '雷/澄清' },
  ];

  return (
    <div>
      <div className="topbar">
        <div className="header-row">
          <div className="page-title">超跌主板</div>
          <div className="header-actions">
            <label className="select-pill" aria-label="临时切换跌幅阈值">
              <select
                value={thresholdStr}
                onChange={(e) => void handleThresholdChange(e.target.value)}
              >
                {PRESET_THRESHOLDS.map((v) => (
                  <option key={v} value={v}>
                    &gt; {v}%
                  </option>
                ))}
                {isCustomThreshold && <option value={thresholdStr}>&gt; {thresholdStr}%</option>}
                <option value="custom">自定义</option>
              </select>
            </label>
            <button
              type="button"
              className="icon-btn"
              onClick={toggleTheme}
              aria-label="切换深浅色"
            >
              {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
            </button>
            <button
              type="button"
              className="icon-btn"
              disabled={refreshing}
              onClick={() => void handleTriggerToday()}
            >
              {refreshing ? '…' : '刷新'}
            </button>
          </div>
        </div>

        <div className={styles.dateRow}>
          <button
            type="button"
            className={styles.stepBtn}
            disabled={dateIdx < 0 || dateIdx >= tradingDates.length - 1}
            onClick={() => stepDate(1)}
            aria-label="上一交易日"
          >
            &lsaquo;
          </button>
          <label className={classNames('select-pill', styles.datePill)} aria-label="选择交易日">
            <select
              value={selectedDate}
              onChange={(e) => void loadDayData(e.target.value, activeThresholdPct)}
            >
              {tradingDates.map((d) => (
                <option key={d} value={d}>
                  {`${d.slice(5)} ${weekdayLabel(d)} · ${dayCounts[d] ?? 0}只 (${d.slice(0, 4)})`}
                </option>
              ))}
            </select>
          </label>
          {tradingDates.length > 0 && selectedDate !== tradingDates[0] && (
            <button
              type="button"
              className={styles.latestBtn}
              onClick={() => void loadDayData(tradingDates[0], activeThresholdPct)}
            >
              最新
            </button>
          )}
          <button
            type="button"
            className={styles.stepBtn}
            disabled={dateIdx <= 0}
            onClick={() => stepDate(-1)}
            aria-label="下一交易日"
          >
            &rsaquo;
          </button>
        </div>
      </div>

      {bannerNotes.length > 0 && (
        <div className={styles.reviewBanner}>{bannerNotes.join(' · ')}</div>
      )}

      <div className={styles.controls}>
        <div
          ref={chipRowRef}
          className={classNames(styles.chips, chipFadeRight && styles.fadeRight)}
          onScroll={updateChipFade}
        >
          {chipItems.map((item) => (
            <button
              key={item.key}
              type="button"
              className={classNames(styles.chip, filterMode === item.key && styles.chipActive)}
              onClick={() => setFilterMode(item.key)}
            >
              {item.label} <span className={styles.chipCount}>{chipCounts[item.key]}</span>
            </button>
          ))}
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
            onClick={() => setSortMode((m) => (m === 'DROP' ? 'STREAK' : 'DROP'))}
          >
            {sortMode === 'DROP' ? '跌幅 ↓' : '连跌 ↓'}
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
        ) : tradingDates.length === 0 ? (
          <div className="empty-state">暂无历史数据。</div>
        ) : filteredStocks.length === 0 ? (
          <div className="empty-state">
            {stocks.length === 0
              ? `当日无收盘跌幅 > ${activeThresholdPct}% 的主板个股`
              : '当前筛选条件下无匹配个股'}
          </div>
        ) : (
          filteredStocks.map((stock) => (
            <StockCard
              key={`${selectedDate}-${stock.code}`}
              stock={stock}
              asOfDate={selectedDate}
              isFavorite={favoriteCodeSet.has(stock.code)}
              onToggleFavorite={(s) => void toggleFavorite(s, selectedDate)}
            />
          ))
        )}
      </div>

      {!loading && filteredStocks.length > 0 && (
        <div className="list-footer">
          已显示 {filteredStocks.length} / {stocks.length} 只 · 业绩按公告日防未来函数匹配
        </div>
      )}
    </div>
  );
}
