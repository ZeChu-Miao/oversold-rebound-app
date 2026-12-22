import { create } from 'zustand';
import type { AppTab, RiskNotice, ThemeMode } from '../types/stock';

const THEME_KEY = 'oversold_theme';

export interface ActiveNoticeModal {
  stockCode: string;
  stockName: string;
  notice: RiskNotice;
}

interface AppStoreState {
  theme: ThemeMode;
  activeTab: AppTab;
  toastMessage: string;
  toastSeq: number;
  noticeModal: ActiveNoticeModal | null;
  pendingReviewDate: string | null;
  initTheme: () => void;
  toggleTheme: () => void;
  setActiveTab: (tab: AppTab, updateHash?: boolean) => void;
  showToast: (msg: string) => void;
  openNoticeModal: (payload: ActiveNoticeModal) => void;
  closeNoticeModal: () => void;
  jumpToReviewDate: (dateStr: string) => void;
  clearPendingReviewDate: () => void;
}

function applyThemeToDom(theme: ThemeMode): void {
  document.documentElement.setAttribute('data-theme', theme);
  const meta = document.getElementById('themeColorMeta');
  if (meta) {
    meta.setAttribute('content', theme === 'dark' ? '#0b0f17' : '#f3f5f8');
  }
}

function resolveInitialTheme(): ThemeMode {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved === 'dark' || saved === 'light') return saved;
  return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches
    ? 'dark'
    : 'light';
}

function resolveInitialTab(): AppTab {
  if (window.location.hash === '#favorites') return 'favorites';
  if (window.location.hash === '#focus') return 'focus';
  return 'review';
}

let toastTimer: number | null = null;

export const useAppStore = create<AppStoreState>((set, get) => ({
  theme: 'light',
  activeTab: resolveInitialTab(),
  toastMessage: '',
  toastSeq: 0,
  noticeModal: null,
  pendingReviewDate: null,

  initTheme: () => {
    const initial = resolveInitialTheme();
    applyThemeToDom(initial);
    set({ theme: initial });
  },

  toggleTheme: () => {
    const next: ThemeMode = get().theme === 'dark' ? 'light' : 'dark';
    localStorage.setItem(THEME_KEY, next);
    applyThemeToDom(next);
    set({ theme: next });
  },

  setActiveTab: (tab, updateHash = true) => {
    set({ activeTab: tab });
    if (updateHash) {
      const nextHash = tab === 'favorites' ? '#favorites' : tab === 'focus' ? '#focus' : '';
      if (window.location.hash !== nextHash) {
        window.history.replaceState(
          null,
          '',
          window.location.pathname + window.location.search + nextHash,
        );
      }
    }
    window.scrollTo({ top: 0 });
  },

  showToast: (msg) => {
    if (toastTimer !== null) window.clearTimeout(toastTimer);
    set((s) => ({ toastMessage: msg, toastSeq: s.toastSeq + 1 }));
    toastTimer = window.setTimeout(() => {
      set({ toastMessage: '' });
      toastTimer = null;
    }, 2200);
  },

  openNoticeModal: (payload) => {
    document.body.style.overflow = 'hidden';
    set({ noticeModal: payload });
  },

  closeNoticeModal: () => {
    document.body.style.overflow = '';
    set({ noticeModal: null });
  },

  jumpToReviewDate: (dateStr) => {
    set({ pendingReviewDate: dateStr });
    get().setActiveTab('review', true);
  },

  clearPendingReviewDate: () => {
    set({ pendingReviewDate: null });
  },
}));
