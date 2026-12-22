import classNames from 'classnames';
import { useState } from 'react';
import { useAppStore } from '../../../stores/useAppStore';
import type { RiskNotice } from '../../../types/stock';
import { cleanNoticeTitle, EASTMONEY_ART_CODE_RE } from '../../../utils/format';
import styles from './index.module.less';

export interface RiskSectionProps {
  stockCode: string;
  stockName: string;
  notices?: RiskNotice[];
}

export function RiskSection({ stockCode, stockName, notices = [] }: RiskSectionProps) {
  const [open, setOpen] = useState(false);
  const openNoticeModal = useAppStore((s) => s.openNoticeModal);

  if (notices.length === 0) return null;

  const hasHigh = notices.some((n) => n.level === 'high');
  const first = notices[0];
  const categories = Array.from(new Set(notices.map((n) => n.category)));
  const shortDate = (first.date || '').slice(5);
  const previewRaw = first.excerpt || cleanNoticeTitle(first.title, stockName);

  return (
    <>
      <div className={styles.subRow} onClick={() => setOpen((v) => !v)}>
        <div className={styles.subLeft}>
          <span className={classNames(styles.pill, hasHigh ? styles.pillHigh : styles.pillClarify)}>
            {categories.join(' · ')}
          </span>
          <span className={classNames(styles.subText, 'num')}>
            {shortDate ? `${shortDate} ${previewRaw}` : previewRaw}
          </span>
        </div>
        <span className={styles.subToggle}>{open ? '收起 ▴' : '详情 ▾'}</span>
      </div>

      <div className={classNames(styles.drawerAnim, open && styles.open)}>
        <div className={styles.drawerInner}>
          <div className={styles.drawer}>
            {notices.map((notice, idx) => {
              const isEM =
                typeof notice.artCode === 'string' && EASTMONEY_ART_CODE_RE.test(notice.artCode);
              const cleanedTitle = cleanNoticeTitle(notice.title, stockName);
              return (
                <div key={`${notice.artCode || notice.title}-${idx}`} className={styles.item}>
                  <div className={styles.itemHead}>
                    <div className={styles.itemMeta}>
                      <span
                        className={classNames(
                          styles.pill,
                          notice.level === 'high' ? styles.pillHigh : styles.pillClarify,
                        )}
                      >
                        {notice.category}
                      </span>
                      <span className="num">{notice.date}</span>
                    </div>
                    {isEM ? (
                      <button
                        type="button"
                        className={styles.linkBtn}
                        onClick={() => openNoticeModal({ stockCode, stockName, notice })}
                      >
                        原文 &rsaquo;
                      </button>
                    ) : notice.url ? (
                      <a
                        className={styles.linkBtn}
                        href={notice.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        referrerPolicy="no-referrer"
                      >
                        原文 &rsaquo;
                      </a>
                    ) : null}
                  </div>
                  {notice.excerpt ? (
                    <>
                      <div className={styles.excerpt}>{notice.excerpt}</div>
                      <div className={styles.titleMuted}>{cleanedTitle}</div>
                    </>
                  ) : (
                    <div className={styles.title}>{cleanedTitle}</div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </>
  );
}
