import React from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import DraftCard from '../DraftCard/DraftCard';
import ProposalCard from './ProposalCard';
import PendingProposalsView from './PendingProposalsView';
import './Proposals.css';

function SendChevronIcon() {
  return (
    <svg
      className="dp-ast-send-icon"
      width="14"
      height="14"
      viewBox="0 0 14 14"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M5 2.75L9.75 7L5 11.25"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Pure presentation surface for 65-assistant-empty-b and 66-assistant-typing-b
 * (plus live conversation messages, inline drafts, and inline proposals).
 *
 * Uses the unified Phase 2 <DopaPalBubble /> character (idle 92px in empty state,
 * thinking 28px in typing row) and Purple & White v1.1 tokens.
 */
export function AssistantConversationSurface({
  messages = [],
  isTyping = false,
  chatInput = '',
  onChangeInput,
  onSendChat,
  pendingProposalCount = 0,
  onOpenProposalsTab,
  openDrafts = [],
  onMakeDraftFromMessage,
  onSyncChatDraft,
  onConfirmDraft,
  onDiscardDraft,
  onProposalUpdatedInChat,
  onProposalReplacedInChat,
  renderAiContent,
  chatEndRef,
  orbMaterial = 'jelly',
  orbPalette = 'plum',
  reducedMotion = false,
  prominentSend = false,
  t,
  dir,
}) {
  const isEmpty = messages.length === 0 && !isTyping;
  const screenId = isTyping
    ? '66-assistant-typing'
    : isEmpty
      ? '65-assistant-empty'
      : '65-assistant-empty';

  const shownDraftIds = new Set(
    messages.flatMap((m) => (m.pendingDrafts || []).map((d) => d.id))
  );
  const recoveredDrafts = openDrafts.filter((d) => !shownDraftIds.has(d.id));

  const starterPrompts = [
    t('assistant.chip1'),
    t('assistant.chip2'),
    t('assistant.chip3'),
  ];

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && onSendChat) {
      onSendChat();
    }
  };

  return (
    <div className="dp-ast-page" dir={dir} data-screen={screenId}>
      <header className="dp-ast-header">
        <span className="dp-ast-kicker">{t('assistant.kicker')}</span>
        <div className="dp-ast-header-row">
          <h1 className="dp-ast-title">
            {isTyping ? t('assistant.thinkingTitle') : t('assistant.startTitle')}
          </h1>
        </div>
        {isTyping && (
          <p className="dp-ast-sub">{t('assistant.thinkingSub')}</p>
        )}
      </header>

      <div className="dp-ast-tabs" role="tablist" aria-label={t('assistant.kicker')}>
        <button
          type="button"
          role="tab"
          aria-selected={true}
          className="dp-ast-tab is-active"
        >
          {t('assistant.tabConversation')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={false}
          className="dp-ast-tab has-badge"
          onClick={onOpenProposalsTab}
        >
          <span>{t('assistant.tabPending')}</span>
          <span className="dp-ast-tab-count">{pendingProposalCount}</span>
        </button>
      </div>

      <div className="dp-ast-body">
        {recoveredDrafts.length > 0 && (
          <div className="dp-ast-recovered-drafts">
            <div className="dp-ast-recovered-label">{t('assistant.openDraftsEarlier')}</div>
            {recoveredDrafts.map((draft) => (
              <DraftCard
                key={draft.id}
                draft={draft}
                disabled={isTyping}
                onSyncDraft={(id, patch) => onSyncChatDraft && onSyncChatDraft(null, id, patch)}
                onConfirm={(d, patch, noDl) => onConfirmDraft && onConfirmDraft(null, d, patch, noDl)}
                onDiscard={(id) => onDiscardDraft && onDiscardDraft(null, id)}
              />
            ))}
          </div>
        )}

        {isEmpty ? (
          <div className="dp-ast-empty-wrap">
            <div className="dp-ast-empty-hero">
              <div className="dp-ast-empty-orb" aria-hidden="true">
                <DopaPalBubble
                  state="idle"
                  size={92}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  reducedMotion={reducedMotion}
                />
              </div>
              <div className="dp-ast-empty-copy">
                <h2 className="dp-ast-empty-heading">{t('assistant.emptyTitle')}</h2>
                <p className="dp-ast-empty-sub">{t('assistant.emptySub')}</p>
              </div>
            </div>

            <div className="dp-ast-starters">
              <span className="dp-ast-eyebrow">{t('assistant.startWith')}</span>
              <div className="dp-ast-starter-row">
                {starterPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="dp-ast-starter-chip"
                    onClick={() => onChangeInput && onChangeInput(prompt)}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
              <p className="dp-ast-starter-hint">{t('assistant.starterHint')}</p>
            </div>
          </div>
        ) : (
          <div className="dp-ast-thread">
            {messages.map((m, i) => (
              <div
                key={i}
                className={`dp-ast-msg-row dp-ast-msg-row--${m.sender === 'user' ? 'user' : 'ai'}`}
              >
                {m.sender !== 'user' && (
                  <div className="dp-ast-msg-orb" aria-hidden="true">
                    <DopaPalBubble
                      state="idle"
                      size={28}
                      material={orbMaterial}
                      paletteId={orbPalette}
                      reducedMotion={reducedMotion}
                    />
                  </div>
                )}

                {m.sender === 'user' ? (
                  <div className="dp-ast-user-bubble" dir="auto">
                    <span>{m.text}</span>
                    {onMakeDraftFromMessage && (
                      <button
                        type="button"
                        className="dp-ast-make-task-btn"
                        disabled={isTyping}
                        title={t('assistant.makeTaskTitle')}
                        onClick={() => onMakeDraftFromMessage(i, m.text)}
                      >
                        {t('assistant.makeTask')}
                      </button>
                    )}
                  </div>
                ) : (
                  <div className="dp-ast-ai-bubble">
                    <div dir="auto">
                      {renderAiContent ? renderAiContent(m.text) : m.text}
                    </div>
                    {Array.isArray(m.toolsExecuted) && m.toolsExecuted.length > 0 && (
                      <div className="dp-ast-tools-row">
                        {m.toolsExecuted.map((toolName, tidx) => (
                          <span key={`${toolName}-${tidx}`} className="dp-ast-tool-pill">
                            {toolName}
                          </span>
                        ))}
                      </div>
                    )}
                    {Array.isArray(m.pendingDrafts) && m.pendingDrafts.length > 0 && (
                      <div className="dp-ast-inline-stack">
                        {m.pendingDrafts.map((draft) => (
                          <DraftCard
                            key={draft.id}
                            draft={draft}
                            disabled={isTyping}
                            onSyncDraft={(id, patch) => onSyncChatDraft && onSyncChatDraft(i, id, patch)}
                            onConfirm={(d, patch, noDl) => onConfirmDraft && onConfirmDraft(i, d, patch, noDl)}
                            onDiscard={(id) => onDiscardDraft && onDiscardDraft(i, id)}
                          />
                        ))}
                      </div>
                    )}
                    {Array.isArray(m.pendingActions) && m.pendingActions.length > 0 && (
                      <div className="dp-ast-inline-stack">
                        {m.pendingActions.map((act) => (
                          <ProposalCard
                            key={act.proposal_id || act.id}
                            proposal={act}
                            mode="inline"
                            disabled={isTyping}
                            onAccepted={(updated, res) =>
                              onProposalUpdatedInChat &&
                              onProposalUpdatedInChat(i, updated, res, t('assistant.proposalAppliedMsg'))
                            }
                            onCancelled={(updated, res) =>
                              onProposalUpdatedInChat &&
                              onProposalUpdatedInChat(i, updated, res, t('assistant.proposalCancelledMsg'))
                            }
                            onProposalReplaced={(oldId, newProp, res) =>
                              onProposalReplacedInChat &&
                              onProposalReplacedInChat(i, oldId, newProp, res)
                            }
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}

            {isTyping && (
              <>
                <div className="dp-ast-msg-row dp-ast-msg-row--ai">
                  <div className="dp-ast-msg-orb" aria-hidden="true">
                    <DopaPalBubble
                      state="thinking"
                      size={28}
                      material={orbMaterial}
                      paletteId={orbPalette}
                      reducedMotion={reducedMotion}
                    />
                  </div>
                  <div className="dp-ast-typing-pill">{t('assistant.thinking')}</div>
                </div>
                <p className="dp-ast-typing-note">{t('assistant.thinkingNote')}</p>
              </>
            )}

            {chatEndRef && <div ref={chatEndRef} />}
          </div>
        )}
      </div>

      {/* Composer stays usable even while thinking (66-assistant-typing-b) */}
      <div className="dp-ast-composer-wrap">
        <div className="dp-ast-composer">
          <input
            type="text"
            className="dp-ast-input"
            value={chatInput}
            onChange={(e) => onChangeInput && onChangeInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={t('assistant.inputPlaceholder')}
          />
          <button
            type="button"
            className={`dp-ast-send-btn${prominentSend ? ' is-prominent' : ''}`}
            disabled={!chatInput.trim() || isTyping}
            onClick={onSendChat}
            aria-label={t('common.send')}
            title={t('common.send')}
          >
            <SendChevronIcon />
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Live Assistant container switching smoothly between Conversation (65-66)
 * and Pending Proposals (67-71) under the single v1.1 header + tab pattern.
 */
export default function AssistantConversationView({
  assistantView = 'chat',
  onChangeAssistantView,
  pendingProposalCount = 0,
  onCountChanged,
  onTasksChanged,
  chatMessages = [],
  isTyping = false,
  chatInput = '',
  onChangeInput,
  onSendChat,
  openDrafts = [],
  onMakeDraftFromMessage,
  onSyncChatDraft,
  onConfirmDraft,
  onDiscardDraft,
  onProposalUpdatedInChat,
  onProposalReplacedInChat,
  renderAiContent,
  chatEndRef,
}) {
  const { t, dir, direction } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const effectiveDir = dir || direction || 'ltr';

  if (assistantView === 'proposals') {
    return (
      <PendingProposalsView
        onTasksChanged={onTasksChanged}
        onCountChanged={onCountChanged}
        onOpenConversation={() => onChangeAssistantView && onChangeAssistantView('chat')}
      />
    );
  }

  return (
    <AssistantConversationSurface
      messages={chatMessages}
      isTyping={isTyping}
      chatInput={chatInput}
      onChangeInput={onChangeInput}
      onSendChat={onSendChat}
      pendingProposalCount={pendingProposalCount}
      onOpenProposalsTab={() => onChangeAssistantView && onChangeAssistantView('proposals')}
      openDrafts={openDrafts}
      onMakeDraftFromMessage={onMakeDraftFromMessage}
      onSyncChatDraft={onSyncChatDraft}
      onConfirmDraft={onConfirmDraft}
      onDiscardDraft={onDiscardDraft}
      onProposalUpdatedInChat={onProposalUpdatedInChat}
      onProposalReplacedInChat={onProposalReplacedInChat}
      renderAiContent={renderAiContent}
      chatEndRef={chatEndRef}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      t={t}
      dir={effectiveDir}
    />
  );
}
