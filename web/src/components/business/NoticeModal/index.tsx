import classNames from 'classnames';
import { useEffect, useRef, useState } from 'react';
import { fetchNoticeDetail } from '../../../services/api';
import { useAppStore } from '../../../stores/useAppStore';
import type { NoticeDetailResponse } from '../../../types/stock';
import { cleanNoticeTitle } from '../../../utils/format';
import styles from './index.module.less';

const detailCache = new Map<string, NoticeDetailResponse>();

export function NoticeModal() {
  const modal = useAppStore((s) => s.noticeModal);
  const closeNoticeModal = useAppStore((s) => s.closeNoticeModal);
  const [detail, setDetail] = useState<NoticeDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && useAppStore.getState().noticeModal) {
        closeNoticeModal();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [closeNoticeModal]);

  useEffect(() => {
    if (!modal || !modal.notice.artCode) {
      setDetail(null);
      setLoading(false);
      return;
    }

    const artCode = modal.notice.artCode;
    const cached = detailCache.get(artCode);
    if (cached) {
      setDetail(cached);
      setLoading(false);
      if (bodyRef.current) bodyRef.current.scrollTop = 0;
      return;
    }

    let cancelled = false;
    setDetail(null);
    setLoading(true);

    fetchNoticeDetail(artCode, modal.stockCode)
      .then((res) => {
        if (cancelled) return;
        if ((res.paragraphs || []).length > 0) {
          detailCache.set(artCode, res);
        }
        setDetail(res);
        setLoading(false);
        if (bodyRef.current) bodyRef.current.scrollTop = 0;
      })
      .catch((err) => {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : '未知错误';
        setDetail({
          artCode,
          title: modal.notice.title,
          noticeDate: modal.notice.date,
          stockName: modal.stockName,
          paragraphs: [],
          pdfUrl: modal.notice.url || '',
          error: `正文加载失败（${msg}）`,
        });
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [modal]);

  const isOpen = Boolean(modal);
  const titleText = modal
    ? cleanNoticeTitle(detail?.title || modal.notice.title || '', modal.stockName)
    : '';
  const paragraphs = detail?.paragraphs || [];
  const pdfUrl = detail?.pdfUrl || modal?.notice.url || '';

  return (
    <div
      className={classNames(styles.mask, isOpen && styles.open)}
      onClick={(e) => {
        if (e.target === e.currentTarget) closeNoticeModal();
      }}
    >
      <div className={styles.sheet} role="dialog" aria-modal="true" aria-labelledby="noticeModalTitle">
        <div className={styles.grab} />
        <div className={styles.head}>
          <div className={styles.headMeta}>
            {modal ? (
              <>
                <span
                  className={classNames(
                    styles.pill,
                    modal.notice.level === 'high' ? styles.pillHigh : styles.pillClarify,
                  )}
                >
                  {modal.notice.category}
                </span>
                <span className="num">
                  {modal.stockName} · {modal.notice.date || ''}
                </span>
              </>
            ) : (
              '公告正文'
            )}
          </div>
          <button type="button" className={styles.closeBtn} onClick={closeNoticeModal}>
            关闭
          </button>
        </div>

        <div ref={bodyRef} className={styles.body}>
          {modal && (
            <>
              <h3 id="noticeModalTitle" className={styles.title}>
                {titleText}
              </h3>
              {loading ? (
                <div className={styles.status}>正在加载正文...</div>
              ) : paragraphs.length === 0 ? (
                <div className={styles.status}>
                  {detail?.error || '暂未提取到纯文字正文'}
                </div>
              ) : (
                <>
                  {paragraphs.map((p, i) => (
                    <p key={i} className={styles.para}>
                      {p}
                    </p>
                  ))}
                  {detail?.truncated && (
                    <div className={styles.note}>
                      公告共 {Number(detail.pageCount || 0)} 页，此处展示前 5 页；如需完整版请点击右下角「浏览器打开 PDF」。
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </div>

        <div className={styles.foot}>
          <span>
            {!loading && detail && paragraphs.length === 0
              ? '未能加载纯文字正文'
              : '站内直读 · 无需离开微信'}
          </span>
          {pdfUrl && (
            <a
              className={styles.pdfLink}
              href={pdfUrl}
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
            >
              浏览器打开 PDF &rsaquo;
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
