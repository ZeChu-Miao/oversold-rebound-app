import { create } from 'zustand';
import {
  deleteFavoriteApi,
  fetchFavorites,
  updateFavoriteNoteApi,
  upsertFavoriteApi,
} from '../services/api';
import type { FavoriteItem, StockRecord } from '../types/stock';
import { useAppStore } from './useAppStore';

interface FavoritesStoreState {
  items: FavoriteItem[];
  codeSet: Set<string>;
  asOfDate: string;
  loadingDetails: boolean;
  loadFavorites: (includeDetails: boolean) => Promise<void>;
  toggleFavorite: (stock: Pick<StockRecord, 'code' | 'name' | 'exchange'> & Partial<StockRecord>, addedDate?: string) => Promise<void>;
  updateNote: (code: string, note: string) => Promise<boolean>;
}

function toCodeSet(items: FavoriteItem[]): Set<string> {
  return new Set(items.map((it) => it.code));
}

export const useFavoritesStore = create<FavoritesStoreState>((set, get) => ({
  items: [],
  codeSet: new Set<string>(),
  asOfDate: '',
  loadingDetails: false,

  loadFavorites: async (includeDetails) => {
    if (includeDetails) set({ loadingDetails: true });
    try {
      const data = await fetchFavorites(includeDetails);
      const items = data.items || [];
      set({
        items,
        codeSet: toCodeSet(items),
        asOfDate: data.asOfDate || get().asOfDate,
      });
    } catch (err) {
      if (includeDetails) {
        const msg = err instanceof Error ? err.message : '未知错误';
        useAppStore.getState().showToast(`收藏详情加载失败：${msg}`);
      }
    } finally {
      if (includeDetails) set({ loadingDetails: false });
    }
  },

  toggleFavorite: async (stock, addedDate) => {
    const { items: prevItems, codeSet } = get();
    const wasFav = codeSet.has(stock.code);
    const { showToast } = useAppStore.getState();

    if (wasFav) {
      const nextItems = prevItems.filter((it) => it.code !== stock.code);
      set({ items: nextItems, codeSet: toCodeSet(nextItems) });
      try {
        await deleteFavoriteApi(stock.code);
        showToast('已取消收藏');
      } catch (err) {
        set({ items: prevItems, codeSet: toCodeSet(prevItems) });
        const msg = err instanceof Error ? err.message : '未知错误';
        showToast(`取消收藏失败：${msg}`);
      }
      return;
    }

    const snapshot =
      stock.close !== undefined && stock.pctChg !== undefined
        ? {
            close: stock.close,
            pctChg: stock.pctChg,
            consecutiveDropDays: stock.consecutiveDropDays ?? 1,
            isOneLineLimitDown: Boolean(stock.isOneLineLimitDown),
          }
        : undefined;

    const optimistic: FavoriteItem = {
      code: stock.code,
      exchange: stock.exchange,
      name: stock.name,
      addedDate: addedDate || '',
      addedAt: new Date().toISOString(),
      snapshot: snapshot ?? null,
      note: '',
      quarters: stock.quarters || [],
      latestQuarter: stock.latestQuarter ?? null,
      latestCumulative: stock.latestCumulative ?? null,
      riskNotices: stock.riskNotices || [],
    };

    const nextItems = [optimistic, ...prevItems.filter((it) => it.code !== stock.code)];
    set({ items: nextItems, codeSet: toCodeSet(nextItems) });

    try {
      const res = await upsertFavoriteApi({
        code: stock.code,
        exchange: stock.exchange,
        name: stock.name,
        addedDate,
        snapshot,
      });
      if (res.item) {
        const merged = [
          { ...optimistic, ...res.item },
          ...get().items.filter((it) => it.code !== stock.code),
        ];
        set({ items: merged, codeSet: toCodeSet(merged) });
      }
      showToast(`已收藏 ${stock.name}`);
    } catch (err) {
      set({ items: prevItems, codeSet: toCodeSet(prevItems) });
      const msg = err instanceof Error ? err.message : '未知错误';
      showToast(`收藏失败：${msg}`);
    }
  },

  updateNote: async (code, note) => {
    const { showToast } = useAppStore.getState();
    try {
      const res = await updateFavoriteNoteApi(code, note);
      const savedNote = res.item ? (res.item.note ?? '') : note;
      set((state) => ({
        items: state.items.map((it) => (it.code === code ? { ...it, note: savedNote } : it)),
      }));
      showToast('备注已保存');
      return true;
    } catch (err) {
      const msg = err instanceof Error ? err.message : '未知错误';
      showToast(`备注保存失败：${msg}`);
      return false;
    }
  },
}));
