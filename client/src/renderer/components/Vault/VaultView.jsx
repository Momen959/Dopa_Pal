import React, { useMemo, useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import InlineErrorLine from '../Common/InlineErrorLine';
import './Vault.css';

/**
 * Isolates LTR numeric ratios/counters (e.g. "2 / 12", "3 MIN") inside RTL text
 * so bidirectional layout never reverses the numerator and denominator.
 */
function isolateLtr(value) {
  return `\u2066${String(value)}\u2069`;
}

/**
 * Shared Vault Article Surface covering:
 *  - 87-vault-article-summary-b (variant='summary')
 *  - 88-vault-article-broken-b  (variant='broken')
 *  - 88-vault-article-stale-b   (variant='stale')
 *  - 90-vault-error-b           (variant='error')
 */
export function VaultArticleSurface({
  variant = 'summary', // 'summary' | 'broken' | 'stale' | 'error'
  kickerText,
  title,
  subText,
  roleLabel,
  sourceName,
  sourceBio,
  whyHere,
  readMinutes = 3,
  attributionText,
  paragraphs = [],
  calloutTitle,
  calloutBody,
  staleDateText,
  pageIndex = 2,
  pageTotal = 12,
  saveError,
  onAllShelves,
  onOpenOriginal,
  onNextPage,
  t,
  dir,
}) {
  const isSummary = variant === 'summary';
  const isBroken = variant === 'broken';
  const isStale = variant === 'stale';
  const isError = variant === 'error';

  const screenAttr =
    isSummary ? '87-vault-article-summary'
      : isBroken ? '88-vault-article-broken'
        : isStale ? '88-vault-article-stale'
          : '90-vault-error';

  const resolvedKicker = kickerText || (
    isSummary
      ? t('vault.kickerSummary')
      : t('vault.kickerShelfArticle', { shelf: 1, index: pageIndex })
  );

  const resolvedSub = subText || (
    isSummary ? t('vault.summarySub')
      : isBroken ? t('vault.brokenSub')
        : isStale ? t('vault.staleSub')
          : t('vault.errorSub')
  );

  const resolvedCalloutTitle = calloutTitle || (
    isSummary ? t('vault.whyNoTextTitle') : t('vault.oneThingTitle')
  );

  const resolvedCalloutBody = calloutBody || (
    isSummary ? t('vault.whyNoTextBody') : ''
  );

  const showBanner = isBroken || isStale;
  const showTopHairline = !showBanner;
  const showPager = !isError;
  const openDisabled = isBroken;

  return (
    <div className="dp-vlt-page" dir={dir} data-screen={screenAttr}>
      <header className="dp-vlt-header">
        <div className="dp-vlt-header-copy">
          <span className="dp-vlt-kicker">{resolvedKicker}</span>
          <h1 className="dp-vlt-title" dir="auto">{title}</h1>
          <p className="dp-vlt-sub">{resolvedSub}</p>
        </div>
        <button
          type="button"
          className="dp-vlt-top-link"
          onClick={onAllShelves}
        >
          {t('vault.allShelves')}
        </button>
      </header>

      <div className="dp-vlt-article-grid">
        {/* Left: Reading Card */}
        <article className="dp-vlt-page-card">
          <div className="dp-vlt-meta-row">
            {roleLabel ? <span className="dp-vlt-role-pill">{roleLabel}</span> : null}
            <span className="dp-vlt-meta-source" dir="auto">{sourceName}</span>
            <button
              type="button"
              className={`dp-vlt-meta-link${!isSummary ? ' dp-vlt-meta-link--underlined' : ''}`}
              onClick={onOpenOriginal}
              disabled={openDisabled}
            >
              {t('vault.originalLink')}
            </button>
            <span className="dp-vlt-time-pill">
              {t('vault.readTimeMin', { min: readMinutes })}
            </span>
          </div>

          {showTopHairline ? <div className="dp-vlt-hairline" /> : null}

          {showBanner ? (
            <div className="dp-vlt-link-banner" role="status">
              <span className="dp-vlt-status-pill">
                {isBroken ? t('vault.brokenBadge') : t('vault.staleBadge')}
              </span>
              <p className="dp-vlt-banner-note">
                {isBroken
                  ? t('vault.brokenNote')
                  : t('vault.staleNote', { date: staleDateText || '' })}
              </p>
            </div>
          ) : null}

          {attributionText ? (
            <p className="dp-vlt-attribution" dir="auto">{attributionText}</p>
          ) : null}

          {isSummary ? (
            <span className="dp-vlt-eyebrow">{t('vault.inDopapalWords')}</span>
          ) : null}

          <div className="dp-vlt-body">
            {paragraphs.map((p, idx) => (
              <p key={idx} className="dp-vlt-paragraph" dir="auto">{p}</p>
            ))}
          </div>

          {resolvedCalloutBody ? (
            <section className="dp-vlt-callout" aria-label={resolvedCalloutTitle}>
              <span className="dp-vlt-callout-kicker">{resolvedCalloutTitle}</span>
              <p className="dp-vlt-callout-body" dir="auto">{resolvedCalloutBody}</p>
            </section>
          ) : null}

          {showPager ? (
            <footer className="dp-vlt-pager-foot">
              <div className="dp-vlt-hairline" />
              <span className="dp-vlt-pager-pill">
                {isolateLtr(`${pageIndex} / ${pageTotal}`)}
              </span>
              <p className="dp-vlt-pager-hint" onClick={onNextPage}>
                {t('vault.pagerHint')}
              </p>
            </footer>
          ) : (
            <footer className="dp-vlt-error-foot">
              <InlineErrorLine
                message={saveError || t('vault.saveFailedError')}
                className="dp-vlt-error-bar"
              />
              <p className="dp-vlt-pager-hint">{t('vault.saveFailedHint')}</p>
            </footer>
          )}
        </article>

        {/* Right: Source Card */}
        <aside className="dp-vlt-source-card" aria-label={t('vault.theSource')}>
          <span className="dp-vlt-source-eyebrow">{t('vault.theSource')}</span>
          {roleLabel ? <span className="dp-vlt-role-pill">{roleLabel}</span> : null}
          <h2 className="dp-vlt-source-name" dir="auto">{sourceName}</h2>
          {sourceBio ? (
            <p className="dp-vlt-source-bio" dir="auto">{sourceBio}</p>
          ) : null}

          <div className="dp-vlt-source-divider" />

          <span className="dp-vlt-eyebrow">{t('vault.whyItIsHere')}</span>
          {whyHere ? (
            <p className="dp-vlt-source-why" dir="auto">{whyHere}</p>
          ) : null}

          <button
            type="button"
            className="dp-vlt-open-btn"
            disabled={openDisabled}
            onClick={onOpenOriginal}
          >
            {t('vault.openOriginal')}
          </button>

          {!openDisabled ? (
            <p className="dp-vlt-open-caption">{t('vault.opensBrowser')}</p>
          ) : null}
        </aside>
      </div>
    </div>
  );
}

/**
 * Reading Room Surface covering:
 *  - 89-vault-empty-b        (searchOpen=false, entries=[])
 *  - 89-vault-search-empty-b (searchOpen=true, query='shoes', entries=[])
 *  - Live reading room when saved entries exist
 */
export function VaultReadingRoomSurface({
  entries = [],
  searchOpen = false,
  searchQuery = '',
  onToggleSearch,
  onSearchChange,
  onClearSearch,
  onSelectEntry,
  formatCaption,
  getDotColor,
  t,
  dir,
}) {
  const trimmedQuery = String(searchQuery || '').trim();
  const isSearchEmpty = searchOpen && trimmedQuery.length > 0 && entries.length === 0;
  const screenAttr = isSearchEmpty ? '89-vault-search-empty' : '89-vault-empty';

  return (
    <div className="dp-vlt-page" dir={dir} data-screen={screenAttr}>
      <header className="dp-vlt-header">
        <div className="dp-vlt-header-copy">
          <span className="dp-vlt-kicker">{t('vault.kicker')}</span>
          <h1 className="dp-vlt-title">{t('vault.readingRoomTitle')}</h1>
          <p className="dp-vlt-sub">{t('vault.readingRoomSub')}</p>
        </div>
        <button
          type="button"
          className="dp-vlt-top-link"
          onClick={onToggleSearch}
        >
          {t('vault.search')}
        </button>
      </header>

      {searchOpen ? (
        <div className="dp-vlt-search-bar">
          <input
            type="text"
            className="dp-vlt-search-input"
            value={searchQuery}
            placeholder={t('vault.searchPlaceholder')}
            aria-label={t('vault.search')}
            onChange={(e) => onSearchChange && onSearchChange(e.target.value)}
          />
          <button
            type="button"
            className="dp-vlt-search-clear"
            onClick={onClearSearch}
          >
            {t('vault.clear')}
          </button>
        </div>
      ) : null}

      {entries.length === 0 ? (
        <section
          className={`dp-vlt-empty-card${searchOpen ? ' dp-vlt-empty-card--with-search' : ''}`}
          aria-live="polite"
        >
          {isSearchEmpty ? (
            <>
              <p className="dp-vlt-empty-title" dir="auto">
                {t('vault.searchEmptyTitle', { query: trimmedQuery })}
              </p>
              <p className="dp-vlt-empty-sub">{t('vault.searchEmptySub')}</p>
            </>
          ) : (
            <p className="dp-vlt-empty-title">{t('vault.emptyText')}</p>
          )}
        </section>
      ) : (
        <div className="dp-vlt-shelf-list">
          {entries.map((entry) => {
            const caption = formatCaption ? formatCaption(entry) : (entry.title || '');
            const dotColor = getDotColor ? getDotColor(entry) : undefined;
            const metaText = entry.priority
              ? `${entry.priority.charAt(0).toUpperCase()}${entry.priority.slice(1)}`
              : '';
            return (
              <button
                key={entry.id}
                type="button"
                className="dp-vlt-shelf-row"
                onClick={() => onSelectEntry && onSelectEntry(entry)}
              >
                <span className="dp-vlt-shelf-row-main">
                  <span
                    className="dp-vlt-shelf-dot"
                    style={dotColor ? { background: dotColor } : undefined}
                  />
                  <span className="dp-vlt-shelf-title" dir="auto">{caption}</span>
                </span>
                {metaText ? <span className="dp-vlt-shelf-meta">{metaText}</span> : null}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

/**
 * Live Vault container wired into Dashboard.jsx (`tab === 'vault'`).
 * Preserves existing interestVaultEntries display and search without adding
 * un-spec'd backend calls (Rule 4).
 */
export default function VaultView({
  entries = [],
  formatVaultCaption,
  getInterestDotColor,
}) {
  const { t, direction } = useLanguage();
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedEntryId, setSelectedEntryId] = useState(null);

  const filteredEntries = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter((item) => {
      const caption = formatVaultCaption ? formatVaultCaption(item) : (item.title || '');
      const desc = item.description || '';
      return caption.toLowerCase().includes(q) || desc.toLowerCase().includes(q);
    });
  }, [entries, searchQuery, formatVaultCaption]);

  const selectedIndex = useMemo(
    () => entries.findIndex((item) => item.id === selectedEntryId),
    [entries, selectedEntryId]
  );
  const selectedEntry = selectedIndex >= 0 ? entries[selectedIndex] : null;

  if (selectedEntry) {
    const caption = formatVaultCaption ? formatVaultCaption(selectedEntry) : (selectedEntry.title || '');
    const paragraphs = selectedEntry.description
      ? String(selectedEntry.description).split(/\n+/).filter(Boolean)
      : [caption];
    const externalUrl = selectedEntry.external_url || selectedEntry.url || '';

    return (
      <VaultArticleSurface
        variant="summary"
        title={caption}
        roleLabel={selectedEntry.source_role || t('vault.kicker')}
        sourceName={selectedEntry.source_name || selectedEntry.category || t('vault.theSource')}
        sourceBio={selectedEntry.source_bio || ''}
        whyHere={selectedEntry.why_here || t('vault.readingRoomSub')}
        readMinutes={Math.max(1, Math.round((selectedEntry.estimated_minutes || 15) / 5))}
        attributionText={t('vault.summaryDisclaimer')}
        paragraphs={paragraphs}
        pageIndex={selectedIndex + 1}
        pageTotal={entries.length}
        onAllShelves={() => setSelectedEntryId(null)}
        onOpenOriginal={() => {
          if (externalUrl && typeof window !== 'undefined') {
            window.open(externalUrl, '_blank', 'noopener,noreferrer');
          }
        }}
        onNextPage={() => {
          if (entries.length > 1) {
            const next = entries[(selectedIndex + 1) % entries.length];
            setSelectedEntryId(next.id);
          }
        }}
        t={t}
        dir={direction}
      />
    );
  }

  return (
    <VaultReadingRoomSurface
      entries={filteredEntries}
      searchOpen={searchOpen}
      searchQuery={searchQuery}
      onToggleSearch={() => setSearchOpen((prev) => !prev)}
      onSearchChange={setSearchQuery}
      onClearSearch={() => setSearchQuery('')}
      onSelectEntry={(entry) => setSelectedEntryId(entry.id)}
      formatCaption={formatVaultCaption}
      getDotColor={getInterestDotColor}
      t={t}
      dir={direction}
    />
  );
}
