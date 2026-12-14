import { PAGE_SIZE } from '../../services/pagination';

interface PagerProps {
  offset: number;
  total: number;
  loading: boolean;
  move: (offset: number) => void;
}

export function Pager({ offset, total, loading, move }: PagerProps) {
  if (!offset && total <= PAGE_SIZE) return null;
  const button = 'px-3 py-2 rounded-lg border border-slate-300 dark:border-white/20 disabled:opacity-40';
  return (
    <nav aria-label="Pagination" className="flex items-center justify-center gap-4 text-sm text-slate-700 dark:text-slate-200">
      <button className={button} disabled={loading || !offset} onClick={() => move(Math.max(0, offset - PAGE_SIZE))}>
        Previous
      </button>
      <span aria-live="polite">{Math.min(total, offset + 1)}–{Math.min(total, offset + PAGE_SIZE)} of {total}</span>
      <button className={button} disabled={loading || offset + PAGE_SIZE >= total} onClick={() => move(offset + PAGE_SIZE)}>
        Next
      </button>
    </nav>
  );
}
