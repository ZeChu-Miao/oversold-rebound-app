import classNames from 'classnames';
import { useEffect, useMemo, useState } from 'react';
import { MoonIcon, SunIcon } from '../../components/base/Icons';
import { FavoriteCard } from '../../components/business/FavoriteCard';
import { useAppStore } from '../../stores/useAppStore';
import { useFavoritesStore } from '../../stores/useFavoritesStore';
import type { FavoriteSortMode } from '../../types/stock';
import { copyTextToClipboard } from '../../utils/format';
import styles from './index.module.less';

const SORT_LABELS: Record<FavoriteSortMode, string> = {
  ADDED: '最新收藏 ↓',
  LIVE_PCT: '今日涨幅 ↓',
  CODE: '代码 ↑',
};

const NEXT_SORT: Record<FavoriteSortMode, FavoriteSortMode> = {
  ADDED: 'LIVE_PCT',
  LIVE_PCT: 'CODE',
  CODE: 'ADDED',
};

export function FavoritesPage() {
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const showToast = useAppStore((s) => s.showToast);
  const jumpToReviewDate = useAppStore((s) => s.jumpToReviewDate);

  const items = useFavoritesStore((s) => s.items);
  const asOfDate = useFavoritesStore((s) => s.asOfDate);
  const loadingDetails = useFavoritesStore((s) => s.loadingDetails);
  const loadFavorites = useFavoritesStore((s) => s.loadFavorites);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const updateNote = useFavoritesStore((s) => s.updateNote);

  const [searchQuery, setSearchQuery] = useState('');
  const [sortMode, setSortMode] = useState<FavoriteSortMode>('ADDED');

  useEffect(() => {
    void loadFavorites(true);
  }, [loadFavorites]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = items.filter((it) => {
      if (!q) return true;
      return (
        String(it.code || '').includes(q) ||
        String(it.name || '').toLowerCase().includes(q) ||
        String(it.note || '').toLowerCase().includes(q)
      );
    });
    return list.slice().sort((a, b) => {
      if (sortMode === 'CODE') return String(a.code).localeCompare(String(b.code));
      if (sortMode === 'LIVE_PCT') {
        const aPct = a.liveQuote?.pctChg ?? -999;
        const bPct = b.liveQuote?.pctChg ?? -999;
        return bPct - aPct || String(a.code).localeCompare(String(b.code));
      }
      return String(b.addedAt || '').localeCompare(String(a.addedAt || ''));
    });
  }, [items, searchQuery, sortMode]);

  const handleCopyCodes = async () => {
    if (filteredItems.length === 0) {
      showToast('暂无可复制的股票代码');
      return;
    }
    try {
      await copyTextToClipboard(filteredItems.map((it) => it.code).join('\n'));
      showToast(`已复制 ${filteredItems.length} 只股票代码`);
    } catch {
      showToast('复制失败，请手动复制');
    }
  };

  return (
    <div>
      <div className="topbar">
        <div className="header-row">
          <div className={classNames('page-title', styles.titleWrap)}>
            <span>我的收藏</span>
            <span className={classNames(styles.countPill, 'num')}>{items.length}</span>
          </div>
          <div className="header-actions">
            <button type="button" className="icon-btn" onClick={() => void handleCopyCodes()}>
              复制代码
            </button>
            <button
              type="button"
              className="icon-btn"
              disabled={loadingDetails}
              onClick={() => void loadFavorites(true)}
            >
              {loadingDetails ? '…' : '刷新'}
            </button>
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
      </div>

      <div className={styles.controls}>
        <input
          className="search-box"
          type="search"
          placeholder="搜索代码、名称或备注"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        <button
          type="button"
          className="sort-btn"
          onClick={() => setSortMode((m) => NEXT_SORT[m])}
        >
          {SORT_LABELS[sortMode]}
        </button>
      </div>

      <div className="stock-list">
        {loadingDetails && (
          <div className={styles.syncHint}>正在更新实时行情、财报与近14天公告…</div>
        )}
        {filteredItems.length === 0 ? (
          <div className="empty-state">
            {items.length === 0
              ? '还没有收藏个股，在每日复盘页点击右侧 ☆ 即可收藏'
              : '无匹配的收藏个股'}
          </div>
        ) : (
          filteredItems.map((item) => (
            <FavoriteCard
              key={item.code}
              item={item}
              asOfDate={asOfDate}
              onRemove={(it) => void toggleFavorite(it)}
              onSaveNote={updateNote}
              onJumpDate={jumpToReviewDate}
            />
          ))
        )}
      </div>

      {filteredItems.length > 0 && (
        <div className="list-footer">
          {asOfDate
            ? `共 ${filteredItems.length} 只收藏 · 服务端同步 · 财报与公告截至 ${asOfDate}`
            : `共 ${filteredItems.length} 只收藏 · 服务端同步`}
        </div>
      )}
    </div>
  );
}
