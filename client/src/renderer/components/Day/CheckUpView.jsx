import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useTheme } from '../../contexts/ThemeContext';
import './Day.css';

/**
 * Morning Check-up Screen (SRS v1.4 FR-DAY-10..14, UI/UX Figure 14 & Table 16).
 *
 * - Same calm shape as onboarding: Orb listening, one question, three choices + free text.
 * - Re-runnable on the same day as a correction (never refused).
 * - Low energy proposes a smaller day and shows what would move before moving anything.
 */
export default function CheckUpView({ onDone, onCancel }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [promptData, setPromptData] = useState(null);
  const [answerText, setAnswerText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getDayCheckup()
      .then(data => {
        setPromptData(data);
        if (data?.pending_resize_proposal) setProposal(data.pending_resize_proposal);
      })
      .catch(() => setError('Could not reach the day check-up right now.'));
  }, []);

  const submitAnswer = async ({ level = null, text = null }) => {
    setSubmitting(true);
    setError('');
    try {
      const res = await api.submitDayCheckup({
        level,
        answerText: text,
        useLlm: true,
      });
      setResult(res);
      setProposal(res?.resize_proposal || null);
    } catch (err) {
      setError(err?.response?.data?.detail || 'Could not save check-up.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    try {
      await api.confirmDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError('Could not apply proposed day resize.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    try {
      await api.cancelDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError('Could not cancel resize proposal.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="dp-ritual-root">
      <DopaPalOrb
        state={submitting ? 'thinking' : (result ? 'done' : 'listening')}
        material={orbMaterial}
        paletteId={orbPalette}
        size={112}
        reducedMotion={reducedMotion}
      />

      {!result ? (
        <>
          <h1 className="dp-ritual-question">
            {promptData?.question || 'Morning. How much do you have today, honestly?'}
          </h1>
          <p className="dp-ritual-sub">
            {promptData?.already_answered_today
              ? `Today is currently set to ${promptData.day_record?.balance_set} energy. Changing it updates today's balance right away.`
              : 'Pick a card or type a line — today will size itself to your answer.'}
          </p>

          <div className="dp-choice-row">
            {(promptData?.choices || [
              { id: 'low', label: 'Not much today', hint: 'Keep the day light and gentle' },
              { id: 'medium', label: 'A few good hours', hint: 'A steady, realistic day' },
              { id: 'high', label: 'Pretty full tank', hint: 'Room for heavier work today' },
            ]).map(choice => (
              <button
                key={choice.id}
                type="button"
                className="dp-choice-card"
                disabled={submitting}
                onClick={() => submitAnswer({ level: choice.id, text: choice.label })}
              >
                <strong>{choice.label}</strong>
                <span>{choice.hint}</span>
              </button>
            ))}
          </div>

          <form
            className="dp-free-row"
            onSubmit={e => {
              e.preventDefault();
              if (answerText.trim()) submitAnswer({ text: answerText.trim() });
            }}
          >
            <input
              type="text"
              className="dp-free-input"
              placeholder="Or write it in your own words (e.g. rough night, running on nothing)…"
              value={answerText}
              disabled={submitting}
              onChange={e => setAnswerText(e.target.value)}
            />
            <button
              type="submit"
              className="dp-btn-plum"
              disabled={submitting || !answerText.trim()}
            >
              {submitting ? 'Setting…' : 'Set today'}
            </button>
          </form>

          {onCancel && (
            <button
              type="button"
              className="dp-quiet-word-btn dp-quiet-word-btn--muted"
              onClick={onCancel}
            >
              Back to Today
            </button>
          )}
        </>
      ) : (
        <>
          <h1 className="dp-ritual-question">
            {result.day_record?.balance_set} energy for today.
          </h1>
          <p className="dp-ritual-sub">{result.reply}</p>

          {proposal && proposal.proposed_moves?.length > 0 ? (
            <div className="dp-proposal-banner" style={{ width: '100%', textAlign: 'left' }}>
              <h2 className="dp-proposal-title">{proposal.reason}</h2>
              <p className="dp-ritual-sub" style={{ textAlign: 'left' }}>
                Nothing has moved yet. Confirm to move these to tomorrow, or keep them on today:
              </p>
              <ul className="dp-proposal-list">
                {proposal.proposed_moves.map(m => (
                  <li key={m.task_id}>
                    <span dir="auto">{m.title}</span>
                    <span>{m.energy_price} energy → {m.proposed_date}</span>
                  </li>
                ))}
              </ul>
              <div className="dp-closeout-actions" style={{ justifyContent: 'flex-start' }}>
                <button
                  type="button"
                  className="dp-btn-plum"
                  disabled={submitting}
                  onClick={handleConfirmProposal}
                >
                  Move these to tomorrow
                </button>
                <button
                  type="button"
                  className="dp-btn-paper"
                  disabled={submitting}
                  onClick={handleCancelProposal}
                >
                  Keep today as is
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              className="dp-btn-plum"
              onClick={() => onDone && onDone()}
            >
              Go to Today
            </button>
          )}
        </>
      )}

      {error && <p className="dp-draft-clay">{error}</p>}
    </div>
  );
}
