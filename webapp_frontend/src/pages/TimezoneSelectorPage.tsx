import { useTranslation } from 'react-i18next';
import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTelegramWebApp, getDevInitData } from '../hooks/useTelegramWebApp';
import { apiClient, ApiError } from '../api/client';
import { Button } from '../components/ui/Button';

// Common timezones grouped by region
const TIMEZONES = [
  { group: 'americas', zones: [
    'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles',
    'America/Toronto', 'America/Mexico_City', 'America/Sao_Paulo', 'America/Buenos_Aires'
  ]},
  { group: 'europe', zones: [
    'Europe/London', 'Europe/Paris', 'Europe/Berlin', 'Europe/Rome', 'Europe/Madrid',
    'Europe/Amsterdam', 'Europe/Stockholm', 'Europe/Moscow', 'Europe/Istanbul'
  ]},
  { group: 'asia', zones: [
    'Asia/Dubai', 'Asia/Karachi', 'Asia/Kolkata', 'Asia/Bangkok', 'Asia/Singapore',
    'Asia/Hong_Kong', 'Asia/Tokyo', 'Asia/Seoul', 'Asia/Shanghai'
  ]},
  { group: 'pacific', zones: [
    'Australia/Sydney', 'Australia/Melbourne', 'Pacific/Auckland', 'Pacific/Honolulu'
  ]},
  { group: 'africa', zones: [
    'Africa/Cairo', 'Africa/Johannesburg', 'Africa/Lagos', 'Africa/Nairobi'
  ]}
];

export function TimezoneSelectorPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { initData, isReady, hapticFeedback } = useTelegramWebApp();
  const [currentTimezone, setCurrentTimezone] = useState<string>('');
  const [selectedTimezone, setSelectedTimezone] = useState<string>('');
  const [detectedTimezone, setDetectedTimezone] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>('');
  const [success, setSuccess] = useState(false);
  const [customTimezone, setCustomTimezone] = useState<string>('');

  // Detect timezone on mount
  useEffect(() => {
    if (isReady) {
      try {
        const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
        setDetectedTimezone(tz);
        setSelectedTimezone(tz);
      } catch (e) {
        console.warn('Failed to detect timezone:', e);
      }
    }
  }, [isReady]);

  // Fetch current timezone
  useEffect(() => {
    const fetchCurrentTimezone = async () => {
      if (!isReady) return;

      try {
        const authData = initData || getDevInitData();
        if (authData) {
          apiClient.setInitData(authData);
        }

        const userInfo = await apiClient.getUserInfo();
        setCurrentTimezone(userInfo.timezone || '');
        if (!selectedTimezone && userInfo.timezone && userInfo.timezone !== 'DEFAULT') {
          setSelectedTimezone(userInfo.timezone);
        }
      } catch (err) {
        console.error('Failed to fetch current timezone:', err);
        if (err instanceof ApiError && err.status === 401) {
          apiClient.clearAuth();
          window.dispatchEvent(new Event('logout'));
          navigate('/', { replace: true });
        }
      } finally {
        setLoading(false);
      }
    };

    fetchCurrentTimezone();
  }, [isReady, initData, navigate, selectedTimezone]);

  const handleSave = async () => {
    const tzToSave = customTimezone.trim() || selectedTimezone;
    
    if (!tzToSave) {
      setError(t('timezonePage.pleaseSelectOrEnterATimezone'));
      return;
    }

    setSaving(true);
    setError('');
    setSuccess(false);

    try {
      const authData = initData || getDevInitData();
      if (authData) {
        apiClient.setInitData(authData);
      }

      // Use force=true to update even if timezone is already set
      await apiClient.updateTimezone(tzToSave, undefined, true);
      
      setSuccess(true);
      hapticFeedback('success');
      
      // Close after a short delay
      setTimeout(() => {
        navigate('/settings', { replace: true });
      }, 1500);
    } catch (err) {
      console.error('Failed to update timezone:', err);
      if (err instanceof ApiError) {
        setError(err.message || t('timezonePage.failedToUpdateTimezonePleaseTryAgain'));
      } else {
        setError(t('timezonePage.failedToUpdateTimezonePleaseTryAgain'));
      }
      hapticFeedback('error');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="page-container">
        <div className="loading">
          <div className="loading-spinner" />
          <div className="loading-text">{t('timezonePage.loading')}</div>
        </div>
      </div>
    );
  }

  return (
    <div className="page-container">
      <div className="timezone-selector">
        {currentTimezone && currentTimezone !== 'DEFAULT' && (
          <div className="timezone-info">
            <p>{t('timezonePage.current')} <strong dir="ltr">{currentTimezone}</strong></p>
          </div>
        )}

        {detectedTimezone && (
          <div className="timezone-suggestion">
            <p>{t('timezonePage.detected')} <strong dir="ltr">{detectedTimezone}</strong></p>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setSelectedTimezone(detectedTimezone);
                setCustomTimezone('');
              }}
              disabled={saving}
            >{t('timezonePage.useDetected')}</Button>
          </div>
        )}

        <div className="timezone-groups">
          <h3>{t('timezonePage.selectFromCommonTimezones')}</h3>
          {TIMEZONES.map(({ group, zones }) => (
            <div key={group} className="timezone-group">
              <h4>{t(`timezonePage.regions.${group}`)}</h4>
              <div className="timezone-buttons">
                {zones.map((tz) => (
                  <button
                    key={tz}
                    dir="ltr"
                    className={`timezone-button ${selectedTimezone === tz ? 'active' : ''}`}
                    onClick={() => {
                      setSelectedTimezone(tz);
                      setCustomTimezone('');
                    }}
                    disabled={saving}
                  >
                    {tz.replace('_', ' ')}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="timezone-custom">
          <h3>{t('timezonePage.custom')}</h3>
          <input
            type="text"
            className="input"
            aria-label={t('settings.timezone')}
            placeholder={t('timezonePage.placeholder')}
            dir="ltr"
            value={customTimezone}
            onChange={(e) => {
              setCustomTimezone(e.target.value);
              if (e.target.value.trim()) {
                setSelectedTimezone('');
              }
            }}
            disabled={saving}
          />
          <p className="help-text">
            {t('timezonePage.customHint')}
          </p>
        </div>

        {error && (
          <div className="error-message">{error}</div>
        )}

        {success && (
          <div className="success-message">{t('timezonePage.timezoneUpdatedSuccessfullyRedirecting')}</div>
        )}

        <div className="timezone-actions">
          <Button
            variant="secondary"
            size="md"
            onClick={() => navigate('/settings', { replace: true })}
            disabled={saving}
          >{t('timezonePage.cancel')}</Button>
          <Button
            variant="primary"
            size="md"
            onClick={handleSave}
            disabled={saving || (!selectedTimezone && !customTimezone.trim())}
          >
            {t(saving ? 'common.saving' : 'timezonePage.save')}
          </Button>
        </div>
      </div>
    </div>
  );
}
