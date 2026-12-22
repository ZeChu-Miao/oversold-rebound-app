import classNames from 'classnames';
import { useEffect, useState } from 'react';
import { BottomNav } from './components/base/BottomNav';
import { Toast } from './components/base/Toast';
import { NoticeModal } from './components/business/NoticeModal';
import { FavoritesPage } from './pages/FavoritesPage';
import { FocusPage } from './pages/FocusPage';
import { ReviewPage } from './pages/ReviewPage';
import { useAppStore } from './stores/useAppStore';
import { useFavoritesStore } from './stores/useFavoritesStore';

export function App() {
  const initTheme = useAppStore((s) => s.initTheme);
  const activeTab = useAppStore((s) => s.activeTab);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const toastMessage = useAppStore((s) => s.toastMessage);

  const favoriteCount = useFavoritesStore((s) => s.items.length);
  const loadFavorites = useFavoritesStore((s) => s.loadFavorites);

  const [showToTop, setShowToTop] = useState(false);

  useEffect(() => {
    initTheme();
    void loadFavorites(false);
  }, [initTheme, loadFavorites]);

  useEffect(() => {
    const onScroll = () => setShowToTop(window.scrollY > 480);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  return (
    <>
      <div className="app-wrap">
        <div style={{ display: activeTab === 'review' ? 'block' : 'none' }}>
          <ReviewPage />
        </div>
        {activeTab === 'focus' && <FocusPage />}
        {activeTab === 'favorites' && <FavoritesPage />}
      </div>

      <BottomNav
        activeTab={activeTab}
        favoriteCount={favoriteCount}
        onChange={(tab) => setActiveTab(tab, true)}
      />

      <button
        type="button"
        className={classNames('to-top', showToTop && 'show')}
        onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
        aria-label="回到顶部"
      >
        ↑ 顶部
      </button>

      <Toast message={toastMessage} />
      <NoticeModal />
    </>
  );
}
