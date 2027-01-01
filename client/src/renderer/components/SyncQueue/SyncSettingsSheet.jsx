import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import InlineErrorLine from '../Common/InlineErrorLine';
import { useLanguage } from '../../contexts/LanguageContext';
import './SyncSettingsSheet.css';

/**
 * Pure presentational Notion & Jira Sync Settings sheet covering all four
 * 6-sync Run 5b states on the unified v1.0 Purple & White shell:
 *   - 114-sync-loading-b  (Database shows "Loading schema…", Title & Interest blank)
 *   - 114-sync-loaded-b   (All Notion & Jira fields hydrated and editable)
 *   - 114-sync-saving-b   (Inputs disabled, Save button shows soft lavender "Saving…")
 *   - 114-sync-error-b    (Inline blush-clay <InlineErrorLine /> directly above footer)
 *
 * Satisfies Flow 4 / Flow 11 sync configuration (FR-SYN-01..13, FR-SET-02).
 */
export function SyncSettingsSheetSurface({
  t,
  dir,
  direction,
  loading = false,
  saving = false,
  error = '',
  notion = {},
  jira = {},
  availableDatabases = [],
  onChangeNotion,
  onChangeJira,
  onSave,
  onClose,
}) {
  const effectiveDir = dir || direction || 'ltr';

  const screenId = loading
    ? '114-sync-loading'
    : saving
      ? '114-sync-saving'
      : error
        ? '114-sync-error'
        : '114-sync-loaded';

  const disabled = saving;

  return (
    <div className="dp-ss-page" dir={effectiveDir} data-screen={screenId}>
      <header className="dp-ss-header">
        <span className="dp-ss-kicker">{t('syncSettings.kicker')}</span>
        <h1 className="dp-ss-title">{t('syncSettings.pageTitle')}</h1>
        <p className="dp-ss-sub">{t('syncSettings.pageSub')}</p>
      </header>

      <div className="dp-ss-stage">
        <div className="dp-ss-backdrop-frame" aria-hidden="true" />

        <section
          className="dp-ss-sheet"
          role="dialog"
          aria-modal="false"
          aria-label={t('syncSettings.sheetTitle')}
        >
          <div className="dp-ss-sheet-head">
            <div className="dp-ss-sheet-head-copy">
              <h2 className="dp-ss-sheet-title">{t('syncSettings.sheetTitle')}</h2>
              <p className="dp-ss-sheet-sub">{t('syncSettings.sheetSub')}</p>
            </div>
            {onClose && (
              <button
                type="button"
                className="dp-ss-close-btn"
                aria-label={t('common.close')}
                onClick={onClose}
              >
                <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                  <path
                    d="M3 3l10 10M13 3L3 13"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            )}
          </div>

          {/* ── NOTION SECTION ─────────────────────────────────────────── */}
          <div className="dp-ss-section">
            <span className="dp-ss-sec-label">{t('syncSettings.notionHeading')}</span>
            <div className="dp-ss-notion-grid">
              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.database')}</span>
                {loading ? (
                  <input
                    type="text"
                    className="dp-ss-input dp-ss-input--loading"
                    value={t('syncSettings.loadingSchema')}
                    readOnly
                    disabled
                  />
                ) : availableDatabases.length > 0 ? (
                  <select
                    className="dp-ss-input dp-ss-select"
                    value={notion.database_id || notion.database || ''}
                    disabled={disabled}
                    onChange={e => onChangeNotion?.('database_id', e.target.value)}
                  >
                    {availableDatabases.map(db => (
                      <option key={db.id} value={db.id}>{db.title}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    className="dp-ss-input"
                    dir="auto"
                    value={notion.database || ''}
                    disabled={disabled}
                    onChange={e => onChangeNotion?.('database', e.target.value)}
                  />
                )}
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.propertyMapping')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="auto"
                  value={notion.property_mapping || ''}
                  disabled={disabled}
                  onChange={e => onChangeNotion?.('property_mapping', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.title')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="auto"
                  value={loading ? '' : (notion.title_field || '')}
                  disabled={disabled || loading}
                  onChange={e => onChangeNotion?.('title_field', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.deadline')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="auto"
                  value={notion.deadline_field || ''}
                  disabled={disabled}
                  onChange={e => onChangeNotion?.('deadline_field', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.interestTag')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="auto"
                  value={loading ? '' : (notion.interest_field || '')}
                  disabled={disabled || loading}
                  onChange={e => onChangeNotion?.('interest_field', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.completionStatus')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="auto"
                  value={notion.status_field || ''}
                  disabled={disabled}
                  onChange={e => onChangeNotion?.('status_field', e.target.value)}
                />
              </label>
            </div>
          </div>

          <div className="dp-ss-rule" />

          {/* ── JIRA SECTION ───────────────────────────────────────────── */}
          <div className="dp-ss-section">
            <span className="dp-ss-sec-label">{t('syncSettings.jiraHeading')}</span>
            <div className="dp-ss-jira-stack">
              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.instanceUrl')}</span>
                <input
                  type="url"
                  className="dp-ss-input"
                  dir="ltr"
                  value={jira.instance_url || ''}
                  disabled={disabled}
                  onChange={e => onChangeJira?.('instance_url', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.email')}</span>
                <input
                  type="email"
                  className="dp-ss-input"
                  dir="ltr"
                  value={jira.email || ''}
                  disabled={disabled}
                  onChange={e => onChangeJira?.('email', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.projectKey')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="ltr"
                  value={jira.project_key || ''}
                  disabled={disabled}
                  onChange={e => onChangeJira?.('project_key', e.target.value)}
                />
              </label>

              <label className="dp-ss-field">
                <span className="dp-ss-field-label">{t('syncSettings.jqlFilter')}</span>
                <input
                  type="text"
                  className="dp-ss-input"
                  dir="ltr"
                  value={jira.jql_filter || ''}
                  disabled={disabled}
                  onChange={e => onChangeJira?.('jql_filter', e.target.value)}
                />
              </label>
            </div>
          </div>

          {/* ── 114-sync-error-b: shared inline blush-clay error line ──── */}
          <InlineErrorLine message={error} className="dp-ss-error" />

          {/* ── Footer ─────────────────────────────────────────────────── */}
          <div className="dp-ss-footer">
            <p className="dp-ss-footnote" dir="auto">{t('syncSettings.footnote')}</p>
            <button
              type="button"
              className={`dp-ss-save-btn${saving ? ' is-saving' : ''}`}
              disabled={saving}
              onClick={() => onSave?.()}
            >
              {saving ? t('syncSettings.saving') : t('common.save')}
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}

/**
 * Live Notion / Jira sync configuration container wired to existing
 * `/sync/notion/settings` and `/sync/jira/settings` endpoints (Rule 4 — zero API changes).
 */
export default function SyncSettingsSheet({ onSaved, onClose }) {
  const { t, dir, direction } = useLanguage();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [availableDatabases, setAvailableDatabases] = useState([]);
  const [notion, setNotion] = useState({
    database_id: '',
    database: '',
    property_mapping: '',
    title_field: '',
    deadline_field: '',
    interest_field: '',
    status_field: '',
  });
  const [jira, setJira] = useState({
    instance_url: '',
    email: '',
    project_key: '',
    jql_filter: '',
  });

  useEffect(() => {
    let alive = true;
    Promise.all([
      api.get('/sync/notion/settings').catch(() => null),
      api.get('/sync/jira/settings').catch(() => null),
      api.get('/sync/notion/databases').catch(() => null),
    ]).then(([nRes, jRes, dbRes]) => {
      if (!alive) return;
      const ns = nRes?.settings || {};
      const js = jRes?.settings || {};
      const dbs = dbRes?.databases || [];
      setAvailableDatabases(dbs);
      const pickedDb = dbs.find(d => d.id === ns.notion_database_id);
      const pm = ns.property_mapping || {};
      setNotion({
        database_id: ns.notion_database_id || '',
        database: pickedDb?.title || ns.notion_database_id || '',
        property_mapping: pm.deadline ? `Deadline → ${pm.deadline}` : '',
        title_field: pm.title || '',
        deadline_field: pm.deadline || '',
        interest_field: pm.interest_tag || '',
        status_field: ns.status_field || '',
      });
      setJira({
        instance_url: js.jira_instance_url || '',
        email: js.jira_email || '',
        project_key: js.jira_project_key || '',
        jql_filter: js.jql_filter || '',
      });
      setLoading(false);
    });
    return () => { alive = false; };
  }, []);

  const handleSave = async () => {
    setSaving(true);
    setError('');
    try {
      await api.put('/sync/notion/settings', {
        settings: {
          notion_database_id: notion.database_id || notion.database,
          status_field: notion.status_field,
          property_mapping: {
            title: notion.title_field,
            deadline: notion.deadline_field,
            interest_tag: notion.interest_field,
          },
        },
      });
      await api.put('/sync/jira/settings', {
        settings: {
          jira_instance_url: jira.instance_url,
          jira_email: jira.email,
          jira_project_key: jira.project_key,
          jql_filter: jira.jql_filter,
        },
      });
      onSaved?.();
      onClose?.();
    } catch {
      setError(t('syncSettings.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <SyncSettingsSheetSurface
      t={t}
      dir={dir}
      direction={direction}
      loading={loading}
      saving={saving}
      error={error}
      notion={notion}
      jira={jira}
      availableDatabases={availableDatabases}
      onChangeNotion={(k, v) => setNotion(prev => ({ ...prev, [k]: v }))}
      onChangeJira={(k, v) => setJira(prev => ({ ...prev, [k]: v }))}
      onSave={handleSave}
      onClose={onClose}
    />
  );
}
