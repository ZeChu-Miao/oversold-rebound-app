import classNames from 'classnames';
import type { StockRecord } from '../../../types/stock';
import { splitPct, tonghuashunUrl } from '../../../utils/format';
import { StarIcon } from '../../base/Icons';
import { FinancialSection } from '../FinancialSection';
import { RiskSection } from '../RiskSection';
import styles from './index.module.less';

export interface StockCardProps {
  stock: StockRecord;
  asOfDate: string;
  isFavorite: boolean;
  onToggleFavorite: (stock: StockRecord) => void;
}

export function StockCard({ stock, asOfDate, isFavorite, onToggleFavorite }: StockCardProps) {
  const { intPart, decPart } = splitPct(stock.pctChg);
  const showStreak = stock.consecutiveDropDays >= 2;

  return (
    <div className="stock-card">
      <div className={styles.cardMain}>
        <a className={styles.cardLink} href={tonghuashunUrl(stock.code)}>
          <div className={styles.cardLeft}>
            <div className={styles.stockTop}>
              <span className={styles.stockName}>{stock.name}</span>
              <span className={classNames(styles.stockMeta, 'num')}>
                {stock.exchange === 'SH' ? 'SH' : 'SZ'} {stock.code}
              </span>
            </div>
            {(showStreak || stock.isOneLineLimitDown) && (
              <div className={styles.tags}>
                {showStreak && (
                  <span className={classNames(styles.tag, styles.tagStreak)}>
                    连续{stock.consecutiveDropDays}天
                  </span>
                )}
                {stock.isOneLineLimitDown && (
                  <span className={classNames(styles.tag, styles.tagLimit)}>一字跌停</span>
                )}
              </div>
            )}
          </div>
          <div className={styles.cardRight}>
            <span className={classNames(styles.pctWrap, 'num')}>
              <span className={styles.pctInt}>{intPart}</span>
              <span className={styles.pctDec}>{decPart}</span>
            </span>
            <div className={classNames(styles.closeHint, 'num')}>
              收 {Number(stock.close).toFixed(2)} &rsaquo;
            </div>
          </div>
        </a>

        <button
          type="button"
          className={classNames(styles.favBtn, isFavorite && styles.favBtnActive)}
          onClick={() => onToggleFavorite(stock)}
          aria-label={isFavorite ? '取消收藏' : '加入收藏'}
        >
          <StarIcon filled={isFavorite} />
        </button>
      </div>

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
