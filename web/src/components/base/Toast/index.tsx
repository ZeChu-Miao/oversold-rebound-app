import styles from './index.module.less';

export interface ToastProps {
  message: string;
}

export function Toast({ message }: ToastProps) {
  if (!message) return null;
  return <div className={styles.toast}>{message}</div>;
}
