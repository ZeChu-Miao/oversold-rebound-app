import classNames from 'classnames';
import type { AppTab } from '../../../types/stock';
import { CalendarIcon, FocusIcon, StarIcon } from '../Icons';
import styles from './index.module.less';

export interface BottomNavProps {
  activeTab: AppTab;
  favoriteCount: number;
  onChange: (tab: AppTab) => void;
}

export function BottomNav({ activeTab, favoriteCount, onChange }: BottomNavProps) {
  return (
    <nav className={styles.nav} aria-label="主导航">
      <div className={styles.inner}>
        <button
          type="button"
          className={classNames(styles.tab, activeTab === 'review' && styles.active)}
          onClick={() => onChange('review')}
        >
          <span className={styles.icon}>
            <CalendarIcon />
          </span>
          <span>每日复盘</span>
        </button>

        <button
          type="button"
          className={classNames(styles.tab, activeTab === 'focus' && styles.active)}
          onClick={() => onChange('focus')}
        >
          <span className={styles.icon}>
            <FocusIcon />
          </span>
          <span>重点关注</span>
        </button>

        <button
          type="button"
          className={classNames(styles.tab, activeTab === 'favorites' && styles.active)}
          onClick={() => onChange('favorites')}
        >
          <span
            className={classNames(
              styles.icon,
              activeTab === 'favorites' && styles.favActiveIcon,
            )}
          >
            <StarIcon filled={activeTab === 'favorites'} size={18} />
            {favoriteCount > 0 && (
              <span className={classNames(styles.badge, 'num')}>
                {favoriteCount > 99 ? '99+' : favoriteCount}
              </span>
            )}
          </span>
          <span>我的收藏</span>
        </button>
      </div>
    </nav>
  );
}
