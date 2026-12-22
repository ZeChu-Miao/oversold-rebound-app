import classNames from 'classnames';
import type { FocusStock } from '../../../types/stock';
import { splitPct, tonghuashunUrl } from '../../../utils/format';
import { StarIcon } from '../../base/Icons';
import { FinancialSection } from '../FinancialSection';
import { RiskSection } from '../RiskSection';
import cardStyles from '../StockCard/index.module.less';
import styles from './index.module.less';

export interface FocusCardProps {
  stock: FocusStock;
  asOfDate: string;
  isFavorite: boolean;
  onToggleFavorite: (stock: FocusStock) => void;
  onJumpDate: (dateStr: string) => void;
}

export function FocusCard({
  stock,
  asOfDate,
  isFavorite,
  onToggleFavorite,
  onJumpDate,
}: FocusCardProps) {
  const { intPart, decPart } = splitPct(stock.pctChg);
  const events = stock.dropEvents || [];

  return (
    <div className="stock-card">
      <div className={cardStyles.cardMain}>
        <a className={cardStyles.cardLink} href={tonghuashunUrl(stock.code)}>
          <div className={cardStyles.cardLeft}>
            <div className={cardStyles.stockTop}>
              <span className={cardStyles.stockName}>{stock.name}</span>
              <span className={classNames(cardStyles.stockMeta, 'num')}>
                {stock.exchange === 'SH' ? 'SH' : 'SZ'} {stock.code}
              </span>
            </div>
            <div className={cardStyles.tags}>
              <span className={classNames(cardStyles.tag, cardStyles.tagStreak)}>
                连续{stock.consecutiveDropDays}天
              </span>
              {stock.isOneLineLimitDown && (
                <span className={classNames(cardStyles.tag, cardStyles.tagLimit)}>一字跌停</span>
              )}
            </div>
          </div>

          <div className={cardStyles.cardRight}>
            <span className={classNames(cardStyles.pctWrap, 'num')}>
              <span className={cardStyles.pctInt}>{intPart}</span>
              <span className={cardStyles.pctDec}>{decPart}</span>
            </span>
            <div className={classNames(cardStyles.closeHint, 'num')}>
              收 {Number(stock.close).toFixed(2)} &rsaquo;
            </div>
          </div>
        </a>

        <button
          type="button"
          className={classNames(cardStyles.favBtn, isFavorite && cardStyles.favBtnActive)}
          onClick={() => onToggleFavorite(stock)}
          aria-label={isFavorite ? '取消收藏' : '加入收藏'}
        >
          <StarIcon filled={isFavorite} />
        </button>
      </div>

      {events.length > 0 && (
        <div className={styles.eventsRow}>
          {events.map((ev) => (
            <button
              key={ev.date}
              type="button"
              className={classNames(styles.eventChip, 'num')}
              onClick={() => onJumpDate(ev.date)}
              title={`查看 ${ev.date} 复盘`}
            >
              <span>{ev.date.slice(5)}</span>
              <span className={styles.eventPct}>{ev.pctChg.toFixed(1)}%</span>
            </button>
          ))}
        </div>
      )}

      <RiskSection
        stockCode={stock.code}
        stockName={stock.name}
        notices={stock.riskNotices}
      />
      <FinancialSection
        quarters={stock.quarters}
        latestQuarter={stock.latestQuarter}
        latestCumulative={stock.latestCumulative}
        asOfDate={asOfDate}
      />
    </div>
  );
}
