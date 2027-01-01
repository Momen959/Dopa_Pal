import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import CounterThemeMiniPreview from './CounterThemeMiniPreview';
import './Counter.css';

function formatPoints(value) {
  const num = Number(value ?? 0);
  if (Number.isNaN(num)) return String(value ?? '0');
  const grouped = String(Math.round(num)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return `\u2066${grouped}\u2069`;
}

function PlayGlyph({ playing = false }) {
  if (playing) {
    return (
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
        <rect x="2.5" y="2" width="2.4" height="8" rx="0.8" fill="currentColor" />
        <rect x="7.1" y="2" width="2.4" height="8" rx="0.8" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg className="dp-cnt-play-glyph" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
      <path d="M3 2.2L9.8 6L3 9.8V2.2Z" fill="currentColor" />
    </svg>
  );
}

function CounterHeader({ balance, subText, t }) {
  return (
    <header className="dp-cnt-header">
      <div className="dp-cnt-header-copy">
        <span className="dp-cnt-kicker">{t('counter.kicker')}</span>
        <h1 className="dp-cnt-title">{t('counter.title')}</h1>
        <p className="dp-cnt-sub">{subText}</p>
      </div>
      <div className="dp-cnt-balance-pill" aria-label={t('counter.balanceLabel')}>
        <span className="dp-cnt-balance-val">
          {t('counter.ppAmount', { amount: formatPoints(balance) })}
        </span>
        <span className="dp-cnt-balance-lbl">{t('counter.balanceLabel')}</span>
      </div>
    </header>
  );
}

/**
 * 79-shop-purchase-refused-b — Counter screen when a purchase is refused
 * because the item costs more than the user's current PP balance.
 */
export function CounterPurchaseRefusedSurface({
  balance = 1240,
  itemName = 'Toy',
  itemDesc = '',
  itemCost = 1680,
  previewVariant = 'toy',
  onDismiss,
  onPreview,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="79-shop-purchase-refused">
      <CounterHeader
        balance={balance}
        subText={t('counter.subDefault')}
        t={t}
      />

      <div className="dp-cnt-refusal" role="alert">
        <div className="dp-cnt-refusal-copy">
          <span className="dp-cnt-refusal-kicker">{t('counter.refusedEyebrow')}</span>
          <span className="dp-cnt-refusal-msg" dir="auto">
            {t('counter.refusedMsg', { item: itemName, balance: formatPoints(balance) })}
          </span>
        </div>
        <button type="button" className="dp-cnt-refusal-dismiss" onClick={onDismiss}>
          {t('counter.dismiss')}
        </button>
      </div>

      <section className="dp-cnt-section" aria-label={t('counter.featuredEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.featuredEyebrow')}</span>
        <article className="dp-cnt-featured-card">
          <div className="dp-cnt-featured-copy">
            <h2 className="dp-cnt-featured-name" dir="auto">{itemName}</h2>
            <p className="dp-cnt-featured-desc" dir="auto">{itemDesc}</p>
            <div className="dp-cnt-price-row">
              <span className="dp-cnt-price-pill">
                {t('counter.ppAmount', { amount: formatPoints(itemCost) })}
              </span>
            </div>
            <div className="dp-cnt-actions-row">
              <button type="button" className="dp-cnt-btn-primary" disabled>
                {t('counter.getItem', { item: itemName })}
              </button>
              <button type="button" className="dp-cnt-btn-text" onClick={onPreview}>
                {t('counter.preview')}
              </button>
            </div>
          </div>
          <CounterThemeMiniPreview
            variant={previewVariant}
            dayLabel={t('counter.previewDay')}
            taskLabel={t('counter.previewTask')}
          />
        </article>
      </section>
    </div>
  );
}

/**
 * 81-counter-featured-b — Featured weekly theme card + What It Changes table.
 */
export function CounterFeaturedSurface({
  balance = 1240,
  itemName = 'Toy',
  itemDesc = '',
  itemCost = 480,
  previewVariant = 'toy',
  changes = [],
  onBuy,
  onPreview,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="81-counter-featured">
      <CounterHeader
        balance={balance}
        subText={t('counter.subDefault')}
        t={t}
      />

      <section className="dp-cnt-section" aria-label={t('counter.featuredEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.featuredEyebrow')}</span>
        <article className="dp-cnt-featured-card">
          <div className="dp-cnt-featured-copy">
            <h2 className="dp-cnt-featured-name" dir="auto">{itemName}</h2>
            <p className="dp-cnt-featured-desc" dir="auto">{itemDesc}</p>
            <div className="dp-cnt-price-row">
              <span className="dp-cnt-price-pill">
                {t('counter.ppAmount', { amount: formatPoints(itemCost) })}
              </span>
              <span className="dp-cnt-price-note">{t('counter.onceYours')}</span>
            </div>
            <div className="dp-cnt-actions-row">
              <button type="button" className="dp-cnt-btn-primary" onClick={onBuy}>
                {t('counter.getItem', { item: itemName })}
              </button>
              <button type="button" className="dp-cnt-btn-outline" onClick={onPreview}>
                {t('counter.preview')}
              </button>
              <span className="dp-cnt-try-hint">{t('counter.tryBeforeBuy')}</span>
            </div>
          </div>
          <CounterThemeMiniPreview
            variant={previewVariant}
            dayLabel={t('counter.previewDay')}
            taskLabel={t('counter.previewTask')}
          />
        </article>
      </section>

      <section className="dp-cnt-section" aria-label={t('counter.whatChangesEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.whatChangesEyebrow')}</span>
        <div className="dp-cnt-changes-card">
          {changes.map((chg, idx) => (
            <div key={idx} className="dp-cnt-change-row">
              <span className="dp-cnt-change-key" dir="auto">{chg.label}</span>
              <span className="dp-cnt-change-val" dir="auto">{chg.detail}</span>
            </div>
          ))}
        </div>
      </section>

      <p className="dp-cnt-footer-note">{t('counter.boughtOnceNote')}</p>
    </div>
  );
}

/**
 * 81-counter-featured-states-b — Owned and Unaffordable states of the featured card.
 */
export function CounterFeaturedStatesSurface({
  balance = 1240,
  itemName = 'Toy',
  itemDesc = '',
  unaffordableCost = 1680,
  previewVariant = 'toy',
  onEquip,
  onPreview,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="81-counter-featured-states">
      <CounterHeader
        balance={balance}
        subText={t('counter.subStates')}
        t={t}
      />

      <section className="dp-cnt-section" aria-label={t('counter.ownedEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.ownedEyebrow')}</span>
        <article className="dp-cnt-featured-card">
          <div className="dp-cnt-featured-copy">
            <h2 className="dp-cnt-featured-name" dir="auto">{itemName}</h2>
            <p className="dp-cnt-featured-desc" dir="auto">{itemDesc}</p>
            <div className="dp-cnt-price-row">
              <span className="dp-cnt-price-pill">{t('counter.badgeOwnedCap')}</span>
              <span className="dp-cnt-price-note">{t('counter.notForSaleOwned')}</span>
            </div>
            <div className="dp-cnt-actions-row">
              <button type="button" className="dp-cnt-btn-primary" onClick={onEquip}>
                {t('shop.equip')}
              </button>
              <button type="button" className="dp-cnt-btn-outline" onClick={onPreview}>
                {t('counter.preview')}
              </button>
              <span className="dp-cnt-try-hint">{t('counter.tryBeforeBuy')}</span>
            </div>
          </div>
          <CounterThemeMiniPreview
            variant={previewVariant}
            dayLabel={t('counter.previewDay')}
            taskLabel={t('counter.previewTask')}
          />
        </article>
      </section>

      <section className="dp-cnt-section dp-cnt-section--tight" aria-label={t('counter.unaffordableEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.unaffordableEyebrow')}</span>
        <article className="dp-cnt-featured-card">
          <div className="dp-cnt-featured-copy">
            <h2 className="dp-cnt-featured-name" dir="auto">{itemName}</h2>
            <p className="dp-cnt-featured-desc" dir="auto">{itemDesc}</p>
            <div className="dp-cnt-price-row">
              <span className="dp-cnt-price-pill">
                {t('counter.ppAmount', { amount: formatPoints(unaffordableCost) })}
              </span>
              <span className="dp-cnt-price-note">
                {t('counter.youHaveBalance', { balance: formatPoints(balance) })}
              </span>
            </div>
            <div className="dp-cnt-actions-row">
              <button type="button" className="dp-cnt-btn-outline" disabled>
                {t('counter.getItem', { item: itemName })}
              </button>
              <button type="button" className="dp-cnt-btn-outline" onClick={onPreview}>
                {t('counter.preview')}
              </button>
              <span className="dp-cnt-try-hint">{t('counter.tryBeforeBuy')}</span>
            </div>
          </div>
          <CounterThemeMiniPreview
            variant={previewVariant}
            dayLabel={t('counter.previewDay')}
            taskLabel={t('counter.previewTask')}
          />
        </article>
      </section>
    </div>
  );
}

/**
 * 82-counter-bands-b — Stacked category bands (Themes · 4, Mixer tracks, Sound bits).
 */
export function CounterBandsSurface({
  balance = 1240,
  themes = [],
  tracks = [],
  soundBits = [],
  onSelectTheme,
  onToggleTrack,
  onPlayBit,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="82-counter-bands">
      <CounterHeader
        balance={balance}
        subText={t('counter.subBands')}
        t={t}
      />

      <section className="dp-cnt-section" aria-label={t('shop.themes')}>
        <span className="dp-cnt-eyebrow">
          {t('counter.themesCountEyebrow', { count: themes.length })}
        </span>
        <p className="dp-cnt-band-sub">{t('counter.themesSub')}</p>
        <div className="dp-cnt-themes-grid-4">
          {themes.map((th) => (
            <article
              key={th.id}
              className="dp-cnt-theme-card"
              onClick={() => onSelectTheme && onSelectTheme(th)}
            >
              <CounterThemeMiniPreview
                variant={th.variant}
                dayLabel={t('counter.previewDay')}
                taskLabel={t('counter.previewTask')}
                compact
              />
              <h2 className="dp-cnt-theme-title" dir="auto">{th.name}</h2>
              <div className="dp-cnt-theme-card-foot">
                <span className={`dp-cnt-price-pill${th.status === 'in_use' ? ' dp-cnt-price-pill--soft' : ''}`}>
                  {th.status === 'in_use'
                    ? t('counter.badgeInUse')
                    : th.status === 'owned'
                      ? t('counter.badgeOwned')
                      : t('counter.ppAmount', { amount: formatPoints(th.cost) })}
                </span>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="dp-cnt-section dp-cnt-section--tight" aria-label={t('counter.mixerEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.mixerEyebrow')}</span>
        <p className="dp-cnt-band-sub">{t('counter.mixerSub')}</p>
        <div className="dp-cnt-tracks-grid">
          {tracks.map((tr) => (
            <div key={tr.id} className="dp-cnt-audio-card">
              <div className="dp-cnt-audio-copy">
                <span className="dp-cnt-audio-name" dir="auto">{tr.name}</span>
                <div className="dp-cnt-audio-pills">
                  <span className="dp-cnt-price-pill dp-cnt-price-pill--soft">
                    {t('counter.ppAmount', { amount: formatPoints(tr.cost) })}
                  </span>
                  <span className={`dp-cnt-price-pill${tr.status === 'in_use' || tr.status === 'locked' ? ' dp-cnt-price-pill--soft' : ''}`}>
                    {tr.status === 'playing'
                      ? t('counter.badgePlaying')
                      : tr.status === 'in_use'
                        ? t('counter.badgeInUse')
                        : tr.status === 'owned'
                          ? t('counter.badgeOwned')
                          : t('counter.badgeLocked')}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className={`dp-cnt-audio-play${tr.status === 'locked' ? ' is-locked' : ''}`}
                aria-label={tr.name}
                onClick={() => onToggleTrack && onToggleTrack(tr)}
              >
                <PlayGlyph playing={tr.status === 'playing'} />
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="dp-cnt-section dp-cnt-section--tight" aria-label={t('counter.soundBitsEyebrow')}>
        <span className="dp-cnt-eyebrow">{t('counter.soundBitsEyebrow')}</span>
        <div className="dp-cnt-bits-grid">
          {soundBits.map((bit) => (
            <div key={bit.id} className="dp-cnt-audio-card">
              <div className="dp-cnt-audio-copy">
                <span className="dp-cnt-audio-name" dir="auto">{bit.name}</span>
                <div className="dp-cnt-audio-pills">
                  <span className="dp-cnt-price-pill dp-cnt-price-pill--soft">
                    {t('counter.ppAmount', { amount: formatPoints(bit.cost) })}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="dp-cnt-audio-play"
                aria-label={bit.name}
                onClick={() => onPlayBit && onPlayBit(bit)}
              >
                <PlayGlyph playing={false} />
              </button>
            </div>
          ))}
        </div>
      </section>

      <p className="dp-cnt-footer-note">{t('counter.moreSectionsNote')}</p>
    </div>
  );
}

/**
 * 83-counter-item-preview-b — Inline expanded preview on a theme card beside
 * sibling themes on the 3-column shelf.
 */
export function CounterItemPreviewSurface({
  balance = 1240,
  themes = [],
  previewingId = 'poster',
  onBuy,
  onClosePreview,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="83-counter-item-preview">
      <CounterHeader
        balance={balance}
        subText={t('counter.subPreview')}
        t={t}
      />

      <section className="dp-cnt-section" aria-label={t('shop.themes')}>
        <span className="dp-cnt-eyebrow">{t('shop.themes')}</span>
        <div className="dp-cnt-themes-grid-3">
          {themes.map((th) => {
            const isExpanded = th.id === previewingId;
            if (isExpanded) {
              return (
                <article key={th.id} className="dp-cnt-shelf-card">
                  <div>
                    <h2 className="dp-cnt-theme-title" dir="auto">{th.name}</h2>
                    <p className="dp-cnt-theme-sub" dir="auto">{th.tagline}</p>
                  </div>
                  <div className="dp-cnt-shelf-divider" />
                  <CounterThemeMiniPreview
                    variant={th.variant}
                    dayLabel={t('counter.previewDay')}
                    taskLabel={t('counter.previewTask')}
                  />
                  <span className="dp-cnt-try-hint">{t('counter.tryBeforeBuy')}</span>
                  <div className="dp-cnt-theme-card-foot dp-cnt-theme-card-foot--split">
                    <button
                      type="button"
                      className="dp-cnt-btn-primary"
                      onClick={() => onBuy && onBuy(th)}
                    >
                      {t('counter.getItem', { item: th.name })}
                    </button>
                    <span className="dp-cnt-price-pill">
                      {t('counter.ppAmount', { amount: formatPoints(th.cost) })}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="dp-cnt-shelf-close"
                    onClick={onClosePreview}
                  >
                    {t('counter.close')}
                  </button>
                </article>
              );
            }

            return (
              <article key={th.id} className="dp-cnt-shelf-card">
                <CounterThemeMiniPreview
                  variant={th.variant}
                  dayLabel={t('counter.previewDay')}
                  taskLabel={t('counter.previewTask')}
                />
                <div>
                  <h2 className="dp-cnt-theme-title" dir="auto">{th.name}</h2>
                  <p className="dp-cnt-theme-sub" dir="auto">{th.tagline}</p>
                </div>
                <div className={`dp-cnt-theme-card-foot${th.status !== 'in_use' ? ' dp-cnt-theme-card-foot--split' : ''}`}>
                  {th.status === 'in_use' ? (
                    <span className="dp-cnt-inuse-pill">{t('counter.badgeInUse')}</span>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="dp-cnt-btn-primary"
                        onClick={() => onBuy && onBuy(th)}
                      >
                        {t('counter.getItem', { item: th.name })}
                      </button>
                      <span className="dp-cnt-price-pill">
                        {t('counter.ppAmount', { amount: formatPoints(th.cost) })}
                      </span>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      </section>
    </div>
  );
}

/**
 * 84-counter-unaffordable-b — 3-column shelf showing an affordable theme,
 * an active theme, and an unaffordable theme with a disabled buy pill.
 */
export function CounterUnaffordableSurface({
  balance = 1240,
  themes = [],
  onBuy,
  t,
  dir,
}) {
  return (
    <div className="dp-cnt-page" dir={dir} data-screen="84-counter-unaffordable">
      <CounterHeader
        balance={balance}
        subText={t('counter.subDefault')}
        t={t}
      />

      <section className="dp-cnt-section" aria-label={t('shop.themes')}>
        <span className="dp-cnt-eyebrow">{t('shop.themes')}</span>
        <div className="dp-cnt-themes-grid-3 dp-cnt-themes-grid-3--stretch">
          {themes.map((th) => {
            const cantAfford = th.status !== 'in_use' && th.status !== 'owned' && Number(th.cost) > Number(balance);
            return (
              <article key={th.id} className="dp-cnt-shelf-card">
                <CounterThemeMiniPreview
                  variant={th.variant}
                  dayLabel={t('counter.previewDay')}
                  taskLabel={t('counter.previewTask')}
                />
                <div>
                  <h2 className="dp-cnt-theme-title" dir="auto">{th.name}</h2>
                  <p className="dp-cnt-theme-sub" dir="auto">{th.tagline}</p>
                </div>
                <div className={`dp-cnt-theme-card-foot${th.status !== 'in_use' ? ' dp-cnt-theme-card-foot--split' : ''}`}>
                  {th.status === 'in_use' ? (
                    <span className="dp-cnt-inuse-pill">{t('counter.badgeInUse')}</span>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="dp-cnt-btn-primary"
                        disabled={cantAfford}
                        onClick={() => onBuy && onBuy(th)}
                      >
                        {t('counter.getItem', { item: th.name })}
                      </button>
                      <span className={`dp-cnt-price-pill${cantAfford ? ' dp-cnt-price-pill--soft' : ''}`}>
                        {t('counter.ppAmount', { amount: formatPoints(th.cost) })}
                      </span>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      </section>

      <p className="dp-cnt-footer-note">{t('counter.unaffordableNote')}</p>
    </div>
  );
}

/**
 * Live Shop / Counter container wired into Dashboard.jsx (`tab === 'shop'`).
 * Preserves existing buyTheme / equipTheme / buyShopItem / equipShopItem logic (Rule 4).
 */
export default function CounterView({
  balance = 0,
  themes = [],
  unlockedThemes = [],
  activeTheme = 'purple-white',
  shopItems = [],
  unlockedShopItems = [],
  activeMusic = 'none',
  purchaseError = '',
  onDismissError,
  onBuyTheme,
  onEquipTheme,
  onBuyShopItem,
  onEquipShopItem,
  onStopMusic,
}) {
  const { t, dir, direction } = useLanguage();
  const effectiveDir = dir || direction || 'ltr';
  const [section, setSection] = useState('bands'); // 'featured' | 'bands'
  const [previewThemeId, setPreviewThemeId] = useState(null);

  const variantMap = {
    'purple-white': 'warm-paper',
    'calmed-light': 'handmade',
    ocean: 'ocean',
    sunset: 'sunset',
    cyber: 'cyber',
    gold: 'midnight-gold',
    default: 'diorama',
  };

  const mappedThemes = themes.map((th) => ({
    id: th.id,
    name: th.name,
    tagline: th.description || '',
    cost: Number(th.cost || 0),
    variant: variantMap[th.id] || 'toy',
    status: activeTheme === th.id
      ? 'in_use'
      : unlockedThemes.includes(th.id)
        ? 'owned'
        : 'available',
  }));

  const musicTracks = shopItems
    .filter((it) => it.type === 'Music')
    .map((it) => ({
      id: it.id,
      name: it.name,
      cost: Number(it.cost || 0),
      raw: it,
      status: activeMusic === it.id
        ? 'playing'
        : unlockedShopItems.includes(it.id)
          ? 'owned'
          : 'locked',
    }));

  const soundBits = shopItems
    .filter((it) => it.type !== 'Music')
    .map((it) => ({
      id: it.id,
      name: it.name,
      cost: Number(it.cost || 0),
      raw: it,
    }));

  const featured = mappedThemes.find((th) => th.status === 'available') || mappedThemes[0] || {
    id: 'sunset',
    name: 'Sunset',
    tagline: '',
    cost: 480,
    variant: 'sunset',
    status: 'available',
  };

  if (purchaseError) {
    return (
      <CounterPurchaseRefusedSurface
        balance={balance}
        itemName={featured.name}
        itemDesc={purchaseError}
        itemCost={featured.cost}
        previewVariant={featured.variant}
        onDismiss={onDismissError}
        onPreview={() => setPreviewThemeId(featured.id)}
        t={t}
        dir={effectiveDir}
      />
    );
  }

  if (previewThemeId) {
    return (
      <CounterItemPreviewSurface
        balance={balance}
        themes={mappedThemes.slice(0, 3)}
        previewingId={previewThemeId}
        onBuy={(th) => {
          if (th.status === 'owned') {
            onEquipTheme && onEquipTheme(th.id);
          } else {
            onBuyTheme && onBuyTheme(th.id, th.cost);
          }
          setPreviewThemeId(null);
        }}
        onClosePreview={() => setPreviewThemeId(null)}
        t={t}
        dir={effectiveDir}
      />
    );
  }

  return (
    <div className="dp-cnt-page" dir={effectiveDir}>
      <CounterHeader
        balance={balance}
        subText={section === 'featured' ? t('counter.subDefault') : t('counter.subBands')}
        t={t}
      />

      <div className="dp-cnt-view-tabs" role="tablist" aria-label={t('counter.title')}>
        <button
          type="button"
          role="tab"
          aria-selected={section === 'bands'}
          className={`dp-cnt-view-tab${section === 'bands' ? ' is-active' : ''}`}
          onClick={() => setSection('bands')}
        >
          {t('counter.tabAll')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === 'featured'}
          className={`dp-cnt-view-tab${section === 'featured' ? ' is-active' : ''}`}
          onClick={() => setSection('featured')}
        >
          {t('counter.tabFeatured')}
        </button>
      </div>

      {section === 'featured' ? (
        <section className="dp-cnt-section">
          <span className="dp-cnt-eyebrow">{t('counter.featuredEyebrow')}</span>
          <article className="dp-cnt-featured-card">
            <div className="dp-cnt-featured-copy">
              <h2 className="dp-cnt-featured-name" dir="auto">{featured.name}</h2>
              <p className="dp-cnt-featured-desc" dir="auto">{featured.tagline}</p>
              <div className="dp-cnt-price-row">
                <span className="dp-cnt-price-pill">
                  {featured.status === 'owned' || featured.status === 'in_use'
                    ? t('counter.badgeOwnedCap')
                    : t('counter.ppAmount', { amount: formatPoints(featured.cost) })}
                </span>
                <span className="dp-cnt-price-note">
                  {featured.status === 'owned' || featured.status === 'in_use'
                    ? t('counter.notForSaleOwned')
                    : t('counter.onceYours')}
                </span>
              </div>
              <div className="dp-cnt-actions-row">
                {featured.status === 'owned' || featured.status === 'in_use' ? (
                  <button
                    type="button"
                    className="dp-cnt-btn-primary"
                    disabled={featured.status === 'in_use'}
                    onClick={() => onEquipTheme && onEquipTheme(featured.id)}
                  >
                    {featured.status === 'in_use' ? t('shop.equipped') : t('shop.equip')}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="dp-cnt-btn-primary"
                    disabled={featured.cost > balance}
                    onClick={() => onBuyTheme && onBuyTheme(featured.id, featured.cost)}
                  >
                    {t('counter.getItem', { item: featured.name })}
                  </button>
                )}
                <button
                  type="button"
                  className="dp-cnt-btn-outline"
                  onClick={() => setPreviewThemeId(featured.id)}
                >
                  {t('counter.preview')}
                </button>
              </div>
            </div>
            <CounterThemeMiniPreview
              variant={featured.variant}
              dayLabel={t('counter.previewDay')}
              taskLabel={t('counter.previewTask')}
            />
          </article>
        </section>
      ) : (
        <>
          <section className="dp-cnt-section">
            <span className="dp-cnt-eyebrow">
              {t('counter.themesCountEyebrow', { count: mappedThemes.length })}
            </span>
            <p className="dp-cnt-band-sub">{t('counter.themesSub')}</p>
            <div className="dp-cnt-themes-grid-4">
              {mappedThemes.map((th) => (
                <article
                  key={th.id}
                  className="dp-cnt-theme-card"
                  onClick={() => {
                    if (th.status === 'owned') {
                      onEquipTheme && onEquipTheme(th.id);
                    } else if (th.status === 'available') {
                      setPreviewThemeId(th.id);
                    }
                  }}
                >
                  <CounterThemeMiniPreview
                    variant={th.variant}
                    dayLabel={t('counter.previewDay')}
                    taskLabel={t('counter.previewTask')}
                    compact
                  />
                  <h2 className="dp-cnt-theme-title" dir="auto">{th.name}</h2>
                  <div className="dp-cnt-theme-card-foot">
                    <span className={`dp-cnt-price-pill${th.status === 'in_use' ? ' dp-cnt-price-pill--soft' : ''}`}>
                      {th.status === 'in_use'
                        ? t('counter.badgeInUse')
                        : th.status === 'owned'
                          ? t('counter.badgeOwned')
                          : t('counter.ppAmount', { amount: formatPoints(th.cost) })}
                    </span>
                  </div>
                </article>
              ))}
            </div>
          </section>

          {musicTracks.length > 0 && (
            <section className="dp-cnt-section dp-cnt-section--tight">
              <span className="dp-cnt-eyebrow">{t('counter.mixerEyebrow')}</span>
              <p className="dp-cnt-band-sub">{t('counter.mixerSub')}</p>
              <div className="dp-cnt-tracks-grid">
                {musicTracks.map((tr) => (
                  <div key={tr.id} className="dp-cnt-audio-card">
                    <div className="dp-cnt-audio-copy">
                      <span className="dp-cnt-audio-name" dir="auto">{tr.name}</span>
                      <div className="dp-cnt-audio-pills">
                        <span className="dp-cnt-price-pill dp-cnt-price-pill--soft">
                          {t('counter.ppAmount', { amount: formatPoints(tr.cost) })}
                        </span>
                        <span className={`dp-cnt-price-pill${tr.status === 'in_use' || tr.status === 'locked' ? ' dp-cnt-price-pill--soft' : ''}`}>
                          {tr.status === 'playing'
                            ? t('counter.badgePlaying')
                            : tr.status === 'owned'
                              ? t('counter.badgeOwned')
                              : t('counter.badgeLocked')}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className={`dp-cnt-audio-play${tr.status === 'locked' ? ' is-locked' : ''}`}
                      onClick={() => {
                        if (tr.status === 'playing') {
                          onStopMusic && onStopMusic();
                        } else if (tr.status === 'owned') {
                          onEquipShopItem && onEquipShopItem(tr.raw);
                        } else {
                          onBuyShopItem && onBuyShopItem(tr.id, tr.cost);
                        }
                      }}
                    >
                      <PlayGlyph playing={tr.status === 'playing'} />
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          {soundBits.length > 0 && (
            <section className="dp-cnt-section dp-cnt-section--tight">
              <span className="dp-cnt-eyebrow">{t('counter.soundBitsEyebrow')}</span>
              <div className="dp-cnt-bits-grid">
                {soundBits.map((bit) => (
                  <div key={bit.id} className="dp-cnt-audio-card">
                    <div className="dp-cnt-audio-copy">
                      <span className="dp-cnt-audio-name" dir="auto">{bit.name}</span>
                      <div className="dp-cnt-audio-pills">
                        <span className="dp-cnt-price-pill dp-cnt-price-pill--soft">
                          {t('counter.ppAmount', { amount: formatPoints(bit.cost) })}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="dp-cnt-audio-play"
                      onClick={() => onEquipShopItem && onEquipShopItem(bit.raw)}
                    >
                      <PlayGlyph playing={false} />
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}
        </>
      )}

      <p className="dp-cnt-footer-note">{t('counter.boughtOnceNote')}</p>
    </div>
  );
}
