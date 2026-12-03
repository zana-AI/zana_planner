import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check } from 'lucide-react';
import { apiClient } from '../../api/client';
import { useTelegramWebApp } from '../../hooks/useTelegramWebApp';
import type { PromiseData } from '../../types';
import { BottomSheet } from '../ui/BottomSheet';

interface AssignContentSheetProps {
  open: boolean;
  contentId: string | null;
  contentTitle: string;
  onClose: () => void;
  onAssigned: (promiseId: string) => void;
}

export function AssignContentSheet({ open, contentId, contentTitle, onClose, onAssigned }: AssignContentSheetProps) {
  const { t } = useTranslation();
  const { hapticFeedback } = useTelegramWebApp();
  const [promises, setPromises] = useState<Array<[string, PromiseData]>>([]);
  const [loading, setLoading] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError('');
    void apiClient.getWeeklyReport()
      .then((report) => {
        if (active) setPromises(Object.entries(report.promises));
      })
      .catch(() => {
        if (active) setError(t('content.loadTasksFailed'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [open, t]);

  const assign = async (promiseId: string) => {
    if (!contentId) return;
    setSavingId(promiseId);
    setError('');
    try {
      await apiClient.assignUserContent(contentId, promiseId);
      hapticFeedback('success');
      onAssigned(promiseId);
      onClose();
    } catch {
      hapticFeedback('error');
      setError(t('content.assignFailed'));
    } finally {
      setSavingId(null);
    }
  };

  return (
    <BottomSheet open={open} onClose={onClose} title={t('content.assignToTask')} subtitle={contentTitle}>
      <div className="plan-content-options">
        {loading ? <p className="plan-content-note">{t('content.loadingTasks')}</p> : null}
        {!loading && promises.map(([promiseId, promise]) => (
          <button
            key={promiseId}
            type="button"
            className="plan-content-option"
            disabled={savingId !== null}
            onClick={() => void assign(promiseId)}
          >
            <span className="plan-content-option-label" dir="auto">{promise.text}</span>
            {savingId === promiseId ? <Check size={18} aria-label={t('common.saving')} /> : <span>#{promiseId}</span>}
          </button>
        ))}
        {!loading && promises.length === 0 ? <p className="plan-content-note">{t('content.noActiveTasks')}</p> : null}
      </div>
      {error ? <p className="plan-content-error">{error}</p> : null}
    </BottomSheet>
  );
}
