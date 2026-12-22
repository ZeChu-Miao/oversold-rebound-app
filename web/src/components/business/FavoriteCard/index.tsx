import classNames from 'classnames';
import { useState } from 'react';
import type { FavoriteItem } from '../../../types/stock';
import { splitPct, tonghuashunUrl } from '../../../utils/format';
import { StarIcon } from '../../base/Icons';
import { FinancialSection } from '../FinancialSection';
import { RiskSection } from '../RiskSection';
import cardStyles from '../StockCard/index.module.less';
import styles from './index.module.less';

export interface FavoriteCardProps {
  item: FavoriteItem;
  asOfDate: string;
  onRemove: (item: FavoriteItem) => void;
  onSaveNote: (code: string, note: string) => Promise<boolean>;
  onJumpDate: (dateStr: string) => void;
}

export function FavoriteCard({
  item,
  asOfDate,
  onRemove,
  onSaveNote,
  onJumpDate,
}: FavoriteCardProps) {
  const [editing, setEditing] = useState(false);
  const [draftNote, setDraftNote] = useState(item.note || '');
  const [saving, setSaving] = useState(false);

  const snap = item.snapshot || null;
  const hasPct = snap !== null && snap.pctChg !== undefined && snap.pctChg !== null;
  const pctParts = hasPct ? splitPct(Number(snap.pctChg)) : null;
  const showStreak = snap !== null && Number(snap.consecutiveDropDays) >= 2;

  const handleStartEdit = () => {
    setDraftNote(item.note || '');
    setEditing(true);
  };

  const handleSave = async () => {
    setSaving(true);
    const ok = await onSaveNote(item.code, draftNote.trim());
    setSaving(false);
    if (ok) setEditing(false);
  };

  return (
    <div className="stock-card">
      <div className={cardStyles.cardMain}>
        <a className={cardStyles.cardLink} href={tonghuashunUrl(item.code)}>
          <div className={cardStyles.cardLeft}>
            <div className={cardStyles.stockTop}>
              <span className={cardStyles.stockName}>{item.name}</span>
              <span className={classNames(cardStyles.stockMeta, 'num')}>
                {item.exchange === 'SH' ? 'SH' : 'SZ'} {item.code}
              </span>
            </div>
            {(showStreak || snap?.isOneLineLimitDown) && (
              <div className={cardStyles.tags}>
                {showStreak && (
                  <span className={classNames(cardStyles.tag, cardStyles.tagStreak)}>
                    收时连续{snap?.consecutiveDropDays}天
                  </span>
                )}
                {snap?.isOneLineLimitDown && (
                  <span className={classNames(cardStyles.tag, cardStyles.tagLimit)}>一字跌停</span>
                )}
              </div>
            )}
          </div>
          <div className={cardStyles.cardRight}>
            {pctParts ? (
              <>
                <span className={classNames(cardStyles.pctWrap, 'num')}>
                  <span className={cardStyles.pctInt}>{pctParts.intPart}</span>
                  <span className={cardStyles.pctDec}>{pctParts.decPart}</span>
                </span>
                {snap?.close !== undefined && snap?.close !== null && (
                  <div className={classNames(cardStyles.closeHint, 'num')}>
                    收 {Number(snap.close).toFixed(2)} &rsaquo;
                  </div>
                )}
              </>
            ) : (
              <div className={cardStyles.closeHint}>行情 &rsaquo;</div>
            )}
          </div>
        </a>

        <button
          type="button"
          className={classNames(cardStyles.favBtn, cardStyles.favBtnActive)}
          onClick={() => onRemove(item)}
          aria-label="取消收藏"
        >
          <StarIcon filled />
        </button>
      </div>

      {editing ? (
        <div className={styles.noteEditor}>
          <input
            className={styles.noteInput}
            type="text"
            maxLength={200}
            autoFocus
            value={draftNote}
            placeholder="写一句复盘备注…"
            onChange={(e) => setDraftNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleSave();
              else if (e.key === 'Escape') setEditing(false);
            }}
          />
          <button
            type="button"
            className={styles.saveBtn}
            disabled={saving}
            onClick={() => void handleSave()}
          >
            保存
          </button>
          <button
            type="button"
            className={styles.cancelBtn}
            onClick={() => setEditing(false)}
          >
            取消
          </button>
        </div>
      ) : (
        <div className={styles.metaBar}>
          <button
            type="button"
            className={classNames(styles.noteBtn, !item.note && styles.emptyNote)}
            onClick={handleStartEdit}
          >
            {item.note ? `备注：${item.note}` : '+ 添加复盘备注'}
          </button>
          {item.addedDate && (
            <button
              type="button"
              className={classNames(styles.dateBtn, 'num')}
              onClick={() => onJumpDate(item.addedDate || '')}
            >
              收于 {item.addedDate.slice(5)} &rsaquo;
            </button>
          )}
        </div>
      )}

      <RiskSection
        stockCode={item.code}
        stockName={item.name}
        notices={item.riskNotices}
      />
      <FinancialSection
        quarters={item.quarters}
        latestQuarter={item.latestQuarter}
        latestCumulative={item.latestCumulative}
        asOfDate={asOfDate || item.addedDate || ''}
      />
    </div>
  );
}
