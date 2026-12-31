import React, { useState, useRef, useCallback, useEffect } from 'react';
import './Bubble.css';
import api from '../../services/api';
import { connectDopaPalSocket } from '../../services/wsClient';
import { useLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { createAudioPlayer } from '../AudioLab/audioEngine';
import DopaPalOrb from '../Orb/DopaPalOrb';
import DraftCard from '../DraftCard/DraftCard';


/* ─── Detect Electron ───────────────────────────────────── */
const IS_ELECTRON = typeof window !== 'undefined' && !!window.electronAPI;

/* ─── API base URL for direct fetch calls (voice upload) ── */
const API_BASE_URL = typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
  ? import.meta.env.VITE_API_BASE_URL : 'http://localhost:8000/api/v1';

/* ─── Window sizes per view ─────────────────────────────── */
const SIZES = {
  icon: [80, 80],
  panel: [480, 360],
  addMenu: [360, 550],
  voice: [360, 550],
  aiSummary: [360, 550],
  aiSummaryDisplay: [360, 550],
  manual: [360, 650],
};

const ORB_SIZE = 68;
const ROOT_PAD_BOTTOM = 6;
const DRAG_PX = 5;

/* ─── Priority auto-calc from due date ──────────────────── */
function calcPriority(dueDateStr) {
  if (!dueDateStr) return 'routine';
  const diff = (new Date(dueDateStr) - new Date()) / (1000 * 60 * 60 * 24);
  if (diff < 3) return 'focus';
  if (diff < 7) return 'flow';
  return 'routine';
}

const PRIORITY_META = {
  focus: { label: 'FOCUS', color: 'var(--color-bubble-mid)' },
  flow: { label: 'FLOW', color: 'var(--color-action)' },
  routine: { label: 'ROUTINE', color: 'var(--color-energy-tier-3-bg)' },
};

/* ─── SVG Icons ─────────────────────────────────────────── */
const Svg = ({ size = 22, children }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    {children}
  </svg>
);

const HomeIcon = () => <Svg><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><polyline points="9 22 9 12 15 12 15 22" /></Svg>;
const PlusIcon = () => <Svg><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="16" /><line x1="8" y1="12" x2="16" y2="12" /></Svg>;
const SparkleIcon = () => <Svg><path d="M12 3l1.5 5.5L19 10l-5.5 1.5L12 17l-1.5-5.5L5 10l5.5-1.5z" /></Svg>;
const MicIcon = () => <Svg><rect x="9" y="3" width="6" height="10" rx="3" /><path d="M5 10a7 7 0 0 0 14 0" /><line x1="12" y1="20" x2="12" y2="22" /><line x1="8" y1="22" x2="16" y2="22" /></Svg>;
const SpeakerIcon = () => <Svg><polygon points="5 8 9 8 13 4 13 20 9 16 5 16" /><path d="M15.5 8.5a3.5 3.5 0 0 1 0 7" /><path d="M18 5a6 6 0 0 1 0 14" /></Svg>;
const PenIcon = () => <Svg><path d="M12 20h9" /><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4Z" /></Svg>;
const ClipboardIcon = () => <Svg><rect x="8" y="2" width="8" height="4" rx="1" ry="1" /><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" /></Svg>;
const CloseIcon = () => <Svg size={11}><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></Svg>;
const BackIcon = () => <Svg size={16}><polyline points="15 18 9 12 15 6" /></Svg>;
const SendIcon = () => <Svg><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></Svg>;
const PlayIcon = () => <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4" /></svg>;

/* ─── Main Bubble ───────────────────────────────────────── */
export default function Bubble() {
  const { t, tp } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [view, setView] = useState('icon'); // icon|panel|addMenu|voice|aiSummary|manual|draft|play|task|mood|reward|empty
  const [panelAnim, setPanelAnim] = useState('');
  const [panelSide, setPanelSide] = useState('left');
  const [recording, setRecording] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [aiText, setAiText] = useState(() => {
    try { return localStorage.getItem('dopapal_bubble_ai_text_v1') || ''; } catch { return ''; }
  });
  const [activeDraft, setActiveDraft] = useState(null);
  const [pendingDrafts, setPendingDrafts] = useState([]);
  const [summaryData, setSummaryData] = useState(null);
  const [userXp, setUserXp] = useState(0);
  const [bubbleTask, setBubbleTask] = useState(null);
  const [stateScore, setStateScore] = useState(75);
  const [focusMode, setFocusMode] = useState(false);
  const [bubbleQueueCount, setBubbleQueueCount] = useState(0);
  const [bubbleQueueItems, setBubbleQueueItems] = useState([]);
  const [activeInterrupt, setActiveInterrupt] = useState(null);
  const [audioMuted, setAudioMuted] = useState(false);
  const [activeMusic, setActiveMusic] = useState('none');
  const [audioVolume, setAudioVolume] = useState(0.55);
  const [rewardCopy, setRewardCopy] = useState('');
  const audioCtxRef = useRef(null);
  const audioPlayerRef = useRef(null);
  const [moodScore, setMoodScore] = useState(null);
  const [moodCheckedToday, setMoodCheckedToday] = useState(false);
  const [playSession, setPlaySession] = useState(null);
  const [playSummary, setPlaySummary] = useState(null);
  const [playDraftDurations, setPlayDraftDurations] = useState({});
  const [task, setTask] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('dopapal_bubble_manual_v1') || 'null');
      if (saved && typeof saved === 'object') return { title: '', duration: '', due: '', notes: '', ...saved };
    } catch { }
    return { title: '', duration: '', due: '', notes: '' };
  });
  const [doorAlertBanner, setDoorAlertBanner] = useState(null);

  const mediaRecorder = useRef(null);
  const audioChunks = useRef([]);

  const drag = useRef({ on: false, sx: 0, sy: 0, wx: 0, wy: 0, moved: false });
  const exitTmr = useRef(null);
  const dragStarted = useRef(false);

  /* ── Resize helper ──────────────────────────────────── */
  const resize = useCallback((viewName) => {
    // Resize is no longer needed since we use a fixed size window and click-through
  }, []);

  /* ── Navigate between views ─────────────────────────── */
  const goTo = useCallback((nextView, anim = 'in') => {
    clearTimeout(exitTmr.current);
    if (nextView === 'icon') {
      setPanelAnim('out');
      exitTmr.current = setTimeout(() => {
        setView('icon');
      }, 160);
    } else {
      setView(nextView);
      setPanelAnim(anim);
    }
  }, []);

  const stateTier = stateScore < 40 ? 'low' : stateScore < 70 ? 'mid' : 'high';
  const stateDotClass = `b-state-dot b-state-dot--${stateTier}`;
  const currentBlock = bubbleTask?.primary_block || null;
  const bonusBlock = bubbleTask?.bonus_blocks?.[0] || null;
  const taskCategory = stateTier === 'low' ? 'coral' : stateTier === 'mid' ? 'blue' : 'amber';
  const taskCategoryLabel = stateTier === 'low' ? t('bubble.needsNudge') : stateTier === 'mid' ? t('bubble.focusTask') : t('bubble.momentumTask');

  const saveMood = async (level) => {
    const today = new Date().toISOString().slice(0, 10);
    const levelMap = { low: 2, medium: 3, high: 5 };
    const score = typeof level === 'string' ? (levelMap[level] || 3) : level;
    setMoodScore(score);
    localStorage.setItem('dopapal_mood_date_v1', today);
    localStorage.setItem('dopapal_last_mood_v1', String(score));
    setMoodCheckedToday(true);
    try {
      const res = await api.submitDayCheckup({
        level: typeof level === 'string' ? level : (score <= 2 ? 'low' : score >= 4 ? 'high' : 'medium'),
        useLlm: false,
      });
      if (res?.day_record?.balance_set != null) {
        setStateScore(res.day_record.balance_set);
      }
    } catch { }
    setTimeout(() => goTo(currentBlock ? 'task' : 'empty'), 320);
  };

  const completeCurrentBlock = async () => {
    if (!currentBlock) return;
    setIsLoading(true);
    try {
      await api.completeSubBlock(currentBlock.sub_block_id);
      setRewardCopy([
        t('bubble.rewardLine1'),
        t('bubble.rewardLine2'),
        t('bubble.rewardLine3'),
      ][Math.floor(Math.random() * 3)]);
      goTo('reward');
      setTimeout(async () => {
        const next = await api.getNextBubbleTask().catch(() => null);
        setBubbleTask(next);
        setStateScore(Number(next?.state_score ?? stateScore));
        goTo(next?.primary_block ? 'task' : 'empty');
      }, 2600);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    const savedXp = localStorage.getItem('dopapal_xp_v3');
    if (savedXp) setUserXp(parseInt(savedXp, 10));

    const loadAudioPrefs = () => {
      const savedMusic = localStorage.getItem('dopapal_active_music_v1') || 'none';
      const savedVolume = parseFloat(localStorage.getItem('dopapal_audio_volume_v1') || '0.55');
      setActiveMusic(savedMusic);
      setAudioVolume(Number.isNaN(savedVolume) ? 0.55 : savedVolume);
    };

    loadAudioPrefs();
    const handleStorage = (event) => {
      if (event.key === 'dopapal_active_music_v1' && event.newValue) {
        setActiveMusic(event.newValue);
      }
      if (event.key === 'dopapal_audio_volume_v1') {
        const nextVolume = parseFloat(event.newValue || '0.55');
        setAudioVolume(Number.isNaN(nextVolume) ? 0.55 : nextVolume);
      }
    };
    window.addEventListener('storage', handleStorage);

    const savedPlay = localStorage.getItem('dopapal_play_state_v1');
    if (savedPlay) {
      try {
        const parsed = JSON.parse(savedPlay);
        setPlaySession(parsed);
      } catch {
        localStorage.removeItem('dopapal_play_state_v1');
      }
    }

    const today = new Date().toISOString().slice(0, 10);
    const moodDate = localStorage.getItem('dopapal_mood_date_v1');
    setAudioMuted(localStorage.getItem('dopapal_audio_muted_v1') === '1');
    setMoodScore(Number(localStorage.getItem('dopapal_last_mood_v1') || 0) || null);
    setMoodCheckedToday(moodDate === today);

    // FR-INT-06/08: hydrate Focus Mode, active interrupts, and quiet queue count from server (survives restart)
    const syncInterruptState = () => {
      api.getInterruptState().then(st => {
        if (!st) return;
        setFocusMode(Boolean(st.focus_mode?.on));
        setBubbleQueueCount(Number(st.bubble_queue_count || 0));
        const hd = (st.active_interrupts || []).find(ev => ev.cls === 'hard_deadline');
        setActiveInterrupt(hd || null);
      }).catch(() => {});
    };
    syncInterruptState();

    api.getNextBubbleTask().then(next => {
      setBubbleTask(next);
      setStateScore(Number(next?.state_score ?? 75));
      if (!moodDate || moodDate !== today) {
        setView('mood');
      } else if (next?.primary_block) {
        setView('task');
      } else {
        setView('empty');
      }
    }).catch(() => { });

    if (IS_ELECTRON && window.electronAPI.onOpenAddMenu) {
      window.electronAPI.onOpenAddMenu(() => {
        goTo('addMenu');
      });
    }

    // FR-CAP-16: global highlight shortcut opens the created Draft Card in Bubble
    if (IS_ELECTRON && window.electronAPI.onOpenDraft) {
      window.electronAPI.onOpenDraft((draft) => {
        if (draft) {
          setActiveDraft(draft);
          setPendingDrafts(prev => [draft, ...prev.filter(d => d.id !== draft.id)]);
          goTo('draft');
        }
      });
    }

    // NFR-AVAIL-04: recover open drafts after restart
    api.getDrafts('draft').then(res => {
      if (Array.isArray(res?.drafts)) setPendingDrafts(res.drafts);
    }).catch(() => {});

    const syncBubble = () => {
      api.getNextBubbleTask().then(next => {
        setBubbleTask(next);
        setStateScore(Number(next?.state_score ?? 75));
      }).catch(() => {});
      syncInterruptState();
    };

    const socket = connectDopaPalSocket({
      path: '/ws/1',
      onEvent: (eventName, data) => {
        if ([
          'task_ingested',
          'task_updated',
          'task_deleted',
          'block_completed',
          'block_undone',
          'schedule_recalculated',
          'state_updated',
          'focus_mode_updated',
          'orb_state_updated',
          'orb_stuck_rerouted',
          'orb_voice_processed',
          'external_synced',
        ].includes(eventName)) {
          if (eventName === 'focus_mode_updated' && typeof data?.is_active === 'boolean') {
            setFocusMode(data.is_active);
            localStorage.setItem('dopapal_focus_mode_v1', data.is_active ? '1' : '0');
          }
          syncBubble();
        } else if (eventName === 'interrupt_delivered' && data?.cls) {
          syncInterruptState();
          if (data.cls === 'hard_deadline') {
            setActiveInterrupt(data);
            goTo('interrupt');
          } else if (data.cls === 'checkup') {
            goTo('mood');
          }
        } else if (eventName === 'sync_queue_updated') {
          // FR-INT-02, FR-INT-08, FR-SYN-11: quiet count update only; never open window or play sound
          syncInterruptState();
        } else if (eventName === 'door_alert' && data?.missing_items?.length) {
          setDoorAlertBanner(data.message || `Missing items: ${data.missing_items.map(m => m.name).join(', ')}`);
          setTimeout(() => setDoorAlertBanner(null), 9000);
        } else if (eventName === 'door_clear') {
          setDoorAlertBanner(null);
        }
      },
    });

    return () => {
      socket.close();
      window.removeEventListener('storage', handleStorage);
      clearTimeout(exitTmr.current);
    };
  }, [goTo]);

  /* Theme/material/palette cross-window sync is handled by ThemeContext.jsx. */

  useEffect(() => {
    if (audioMuted || !activeMusic || activeMusic === 'none') {
      audioPlayerRef.current?.stop();
      audioPlayerRef.current = null;
      return;
    }

    if (!audioCtxRef.current) {
      audioCtxRef.current = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioCtxRef.current.state === 'suspended') {
      audioCtxRef.current.resume();
    }

    const spec = activeMusic;

    if (audioPlayerRef.current?.soundId !== activeMusic) {
      audioPlayerRef.current?.stop();
      audioPlayerRef.current = createAudioPlayer(audioCtxRef.current, spec, audioVolume);
      if (audioPlayerRef.current) audioPlayerRef.current.soundId = activeMusic;
    } else if (audioPlayerRef.current) {
      audioPlayerRef.current.setVolume(audioVolume);
    }

    return () => {
      audioPlayerRef.current?.stop();
      audioPlayerRef.current = null;
    };
  }, [activeMusic, audioMuted, audioVolume]);

  useEffect(() => {
    const poll = setInterval(() => {
      const savedMusic = localStorage.getItem('dopapal_active_music_v1') || 'none';
      const savedVolume = parseFloat(localStorage.getItem('dopapal_audio_volume_v1') || '0.55');
      if (savedMusic !== activeMusic) setActiveMusic(savedMusic);
      if (!Number.isNaN(savedVolume) && savedVolume !== audioVolume) setAudioVolume(savedVolume);
    }, 2200);
    return () => clearInterval(poll);
  }, [activeMusic, audioVolume]);

  useEffect(() => {
    if (!playSession?.current || playSession.stage !== 'running') return;
    const timer = setInterval(() => {
      setPlaySession(prev => {
        if (!prev?.current || prev.stage !== 'running') return prev;
        const queue = prev.queue.slice();
        const current = { ...queue[prev.currentIndex] };
        current.remaining_seconds -= 1;
        queue[prev.currentIndex] = current;
        return {
          ...prev,
          queue,
          current,
          overallSeconds: prev.overallSeconds - 1,
        };
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [playSession?.currentIndex, playSession?.current, playSession?.stage]);

  useEffect(() => {
    if (playSession) {
      localStorage.setItem('dopapal_play_state_v1', JSON.stringify(playSession));
    } else {
      localStorage.removeItem('dopapal_play_state_v1');
    }
  }, [playSession]);

  /* ── Click-through logic ───────────────────────────── */
  useEffect(() => {
    if (!IS_ELECTRON) return;
    if (view !== 'icon') {
      window.electronAPI.setIgnoreMouse(false);
    }
    const handleMouseMove = (e) => {
      // Never interfere while a window drag is in progress
      if (drag.current.on) return;

      if (view !== 'icon') {
        window.electronAPI.setIgnoreMouse(false);
        return;
      }
      // If mouse is directly over the body, root, or transparent SVG, pass clicks through!
      const target = e.target;
      const isTransparent =
        target === document.body ||
        target === document.documentElement ||
        target.classList.contains('b-root');

      window.electronAPI.setIgnoreMouse(isTransparent);
    };
    window.addEventListener('mousemove', handleMouseMove);
    return () => window.removeEventListener('mousemove', handleMouseMove);
  }, [view]);

  const isDragBlocked = (target) => {
    if (!target || !target.closest) return false;
    return !!target.closest('button, input, textarea, select, option, a, [role="button"], [data-no-drag]');
  };

  const toSeconds = (minutes) => Math.max(0, Math.round(Number(minutes || 0) * 60));
  const formatClock = (seconds) => {
    const sign = seconds < 0 ? '-' : '';
    const abs = Math.abs(seconds);
    const mins = Math.floor(abs / 60);
    const secs = abs % 60;
    return `${sign}${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  };

  const buildPlayQueue = useCallback((next) => {
    const queue = [
      ...(next?.primary_block ? [next.primary_block] : []),
      ...(next?.bonus_blocks || []).slice(0, 1),
    ];

    return queue.map((item, index) => {
      const key = String(item.sub_block_id ?? index);
      const draftMinutes = playDraftDurations[key];
      const minutes = Number.isFinite(Number(draftMinutes)) && Number(draftMinutes) > 0
        ? Number(draftMinutes)
        : Number(item.duration_minutes || 1);
      const normalizedMinutes = Math.max(1, minutes);
      return {
        ...item,
        original_minutes: normalizedMinutes,
        remaining_seconds: toSeconds(normalizedMinutes),
        completed: false,
        overtime: 0,
      };
    });
  }, [playDraftDurations]);

  const startPlayMode = useCallback(async () => {
    const next = await api.getNextBubbleTask();
    const queue = buildPlayQueue(next);
    if (!queue.length) return;
    setPlaySummary(null);
    setPlaySession({
      active: true,
      stage: 'setup',
      queue,
      currentIndex: 0,
      current: null,
      overallSeconds: queue.reduce((sum, item) => sum + item.remaining_seconds, 0),
      bonusXp: 0,
      penaltyXp: 0,
      netXp: 0,
    });
    goTo('play');
  }, [buildPlayQueue, goTo]);

  const beginPlayRun = useCallback(() => {
    setPlaySession(prev => {
      if (!prev?.queue?.length) return prev;
      const queue = prev.queue.map((item, index) => index === 0 ? { ...item, remaining_seconds: Math.max(1, item.remaining_seconds) } : item);
      return {
        ...prev,
        stage: 'running',
        currentIndex: 0,
        current: queue[0],
        queue,
        overallSeconds: queue.reduce((sum, item) => sum + item.remaining_seconds, 0),
        bonusXp: 0,
        penaltyXp: 0,
        netXp: 0,
      };
    });
  }, []);

  const closePlayMode = useCallback(() => {
    setPlaySession(null);
    setPlaySummary(null);
    setPlayDraftDurations({});
  }, []);

  const shiftPlayQueue = useCallback((index, delta) => {
    setPlaySession(prev => {
      if (!prev) return prev;
      const nextIndex = index + delta;
      if (nextIndex < 0 || nextIndex >= prev.queue.length) return prev;
      const queue = prev.queue.slice();
      const [item] = queue.splice(index, 1);
      queue.splice(nextIndex, 0, item);
      const currentIndex = prev.current
        ? queue.findIndex(entry => entry.sub_block_id === prev.current.sub_block_id)
        : 0;
      return {
        ...prev,
        queue,
        currentIndex,
        current: prev.current ? (queue[currentIndex] || null) : null,
        overallSeconds: queue.reduce((sum, entry) => sum + entry.remaining_seconds, 0),
      };
    });
  }, []);

  const updatePlayDuration = useCallback((blockId, value) => {
    const key = String(blockId);
    setPlayDraftDurations(prev => ({ ...prev, [key]: value }));
    setPlaySession(prev => {
      if (!prev) return prev;
      const queue = prev.queue.map(item => {
        if (String(item.sub_block_id) !== key) return item;
        const minutes = Math.max(1, Number(value) || item.original_minutes || 1);
        const remaining = Math.max(1, toSeconds(minutes));
        return {
          ...item,
          original_minutes: minutes,
          remaining_seconds: remaining,
        };
      });
      const current = queue[prev.currentIndex] || null;
      return {
        ...prev,
        queue,
        current,
        overallSeconds: queue.reduce((sum, entry) => sum + entry.remaining_seconds, 0),
      };
    });
  }, []);

  const finishPlayBlock = useCallback(async () => {
    if (!playSession?.current) return;
    const current = playSession.current;
    const earnedBase = Math.max(20, Math.round((current.original_minutes * 60) / 8));
    const bonus = Math.max(0, Math.round(Math.max(0, current.remaining_seconds) / 10));
    const penalty = current.remaining_seconds < 0 ? Math.min(earnedBase, Math.round(Math.abs(current.remaining_seconds) / 8)) : 0;
    const net = Math.max(0, earnedBase + bonus - penalty);

    try {
      await api.completeSubBlock(current.sub_block_id);
    } catch (err) {
      console.error('Failed to complete play block:', err);
    }

    setUserXp(x => {
      const nx = x + net;
      localStorage.setItem('dopapal_xp_v3', nx);
      return nx;
    });

    const totalBonusXp = (playSession.bonusXp || 0) + bonus;
    const totalPenalty = (playSession.penaltyXp || 0) + penalty;
    const totalNetXp = (playSession.netXp || 0) + net;

    const completedQueue = playSession.queue.map((item, idx) => idx === playSession.currentIndex ? {
      ...item,
      completed: true,
      actualSeconds: Math.max(0, item.original_minutes * 60 - item.remaining_seconds),
    } : item);
    const nextIndex = playSession.currentIndex + 1;
    const nextCurrent = completedQueue[nextIndex] || null;

    if (!nextCurrent) {
      setPlaySummary({
        totalBlocks: completedQueue.length,
        totalBaseXp: completedQueue.reduce((sum, item) => sum + Math.max(20, Math.round((item.original_minutes * 60) / 8)), 0),
        totalBonusXp,
        totalPenalty,
        netXp: totalNetXp,
        blocks: completedQueue,
      });
      setPlaySession(null);
      return;
    }

    setPlaySession({
      ...playSession,
      queue: completedQueue,
      currentIndex: nextIndex,
      current: nextCurrent,
      stage: 'running',
      overallSeconds: Math.max(0, playSession.overallSeconds - (current.original_minutes * 60)),
      bonusXp: totalBonusXp,
      penaltyXp: totalPenalty,
      netXp: totalNetXp,
    });
  }, [playSession]);

  /* ── Drag (now works from orb + empty bubble background) ─────────── */
  const beginBubbleDrag = useCallback((e) => {
    if (!IS_ELECTRON || e.button !== 0) return;
    if (isDragBlocked(e.target)) return;

    e.preventDefault();
    e.stopPropagation();

    // Mark drag active immediately (suppresses click-through) but window
    // position will arrive asynchronously via IPC invoke.
    drag.current = { on: true, sx: e.screenX, sy: e.screenY, moved: false };
    dragStarted.current = false;

    const onMove = (mv) => {
      const d = drag.current;
      if (!d.on) return;
      // Wait until the main process has returned the real window position
      if (d.wx === undefined) return;

      if (!d.moved && Math.hypot(mv.screenX - d.sx, mv.screenY - d.sy) > DRAG_PX) {
        d.moved = true;
        dragStarted.current = true;
      }

      if (d.moved) {
        if (window.electronAPI.setWindowPosition) {
          const scale = window.devicePixelRatio || 1;
          const x = d.wx + (mv.screenX - d.sx) / scale;
          const y = d.wy + (mv.screenY - d.sy) / scale;
          window.electronAPI.setWindowPosition(x, y);
        }

        const screenLeft = window.screen.availLeft || 0;
        setPanelSide((mv.screenX - screenLeft) > (window.screen.width / 2) ? 'left' : 'right');
      }
    };

    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);

      if (dragStarted.current && window.electronAPI.stopBubbleDrag) {
        window.electronAPI.stopBubbleDrag();
      }

      if (!drag.current.moved) {
        if (view === 'icon') {
          const screenLeft = window.screen.availLeft || 0;
          setPanelSide((window.screenX - screenLeft) > (window.screen.width / 2) ? 'left' : 'right');
          // Mid-sprint, the orb reopens the single-focus run; otherwise the orbital menu.
          goTo(playSession?.stage === 'running' ? 'play' : 'panel');
        } else {
          goTo('icon');
        }
      }

      drag.current.on = false;
      dragStarted.current = false;
    };

    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);

    // Fetch the real window position from the main process (avoids stale
    // window.screenX/Y in the renderer).  wx/wy are set once the response
    // arrives; until then onMove returns early.
    window.electronAPI.getWindowPosition().then(({ x, y }) => {
      const d = drag.current;
      d.wx = x;
      d.wy = y;
    });
  }, [view, goTo, playSession]);

  /* ── NFR-AVAIL-04: persist typed capture text across restarts ── */
  useEffect(() => {
    try {
      if (aiText) localStorage.setItem('dopapal_bubble_ai_text_v1', aiText);
      else localStorage.removeItem('dopapal_bubble_ai_text_v1');
    } catch { }
  }, [aiText]);

  useEffect(() => {
    try {
      if (task.title || task.duration || task.due || task.notes) {
        localStorage.setItem('dopapal_bubble_manual_v1', JSON.stringify(task));
      } else {
        localStorage.removeItem('dopapal_bubble_manual_v1');
      }
    } catch { }
  }, [task]);

  /* ── Single-gate capture submit → always creates a TaskDraft (FR-CAP-03..16) ── */
  const parseOptionalDurationHours = (raw) => {
    const dStr = String(raw || '').trim().toLowerCase();
    if (!dStr) return null; // Rule #5: never invent effort when omitted
    if (dStr === '15m' || dStr === '15 minutes') return 0.25;
    if (dStr === '30m' || dStr === '30 minutes') return 0.5;
    if (dStr === '45m' || dStr === '45 minutes') return 0.75;
    if (dStr === '1h' || dStr === '1 hour') return 1.0;
    if (dStr === '2h' || dStr === '2 hours') return 2.0;
    if (dStr === 'half-day') return 4.0;
    if (dStr === 'full-day') return 8.0;
    const match = dStr.match(/^([\d.]+)\s*(h|m|hour|min)?/);
    if (match) {
      const val = parseFloat(match[1]);
      if (!Number.isFinite(val) || val <= 0) return null;
      const unit = match[2];
      if (unit && unit.startsWith('m')) return Math.max(0.25, val / 60.0);
      if (unit && unit.startsWith('h')) return val;
      return val > 10 ? Math.max(0.25, val / 60.0) : val;
    }
    return null;
  };

  const submitTask = useCallback(async (source) => {
    setIsLoading(true);
    try {
      let res = null;
      if (source === 'manual') {
        const hours = parseOptionalDurationHours(task.duration);
        const rawText = task.notes?.trim()
          ? `${task.title.trim()}. ${task.notes.trim()}`
          : task.title.trim();
        res = await api.createDraft({
          rawText,
          title: task.title.trim(),
          deadline: task.due ? task.due : null,
          estimatedHours: hours,
          sourceType: 'manual',
        });
      } else if (source === 'ai') {
        res = await api.createDraft({
          rawText: aiText.trim(),
          sourceType: 'highlight',
        });
      }

      if (res?.draft) {
        setActiveDraft(res.draft);
        setPendingDrafts(prev => [res.draft, ...prev.filter(d => d.id !== res.draft.id)]);
        setTask({ title: '', duration: '', due: '', notes: '' });
        setAiText('');
        goTo('draft');
      }
    } catch (e) {
      console.error("Failed to create draft:", e);
      alert("Could not prepare draft: " + (e?.response?.data?.detail || e.message));
    } finally {
      setIsLoading(false);
    }
  }, [task, aiText, goTo]);

  const handleBubbleSyncDraft = useCallback(async (draftId, patch) => {
    const res = await api.updateDraft(draftId, patch);
    if (res?.draft) {
      setActiveDraft(res.draft);
      setPendingDrafts(prev => prev.map(d => (d.id === draftId ? res.draft : d)));
    }
    return res?.draft || null;
  }, []);

  const handleBubbleConfirmDraft = useCallback(async (draft, patch, allowNoDeadline) => {
    const upd = await api.updateDraft(draft.id, patch);
    const latest = upd?.draft || draft;
    const res = await api.confirmDraft(latest.id, Boolean(allowNoDeadline || latest.no_deadline_confirmed));
    setActiveDraft(res?.draft || { ...latest, status: 'confirmed' });
    setPendingDrafts(prev => prev.filter(d => d.id !== draft.id));
    api.getNextBubbleTask().then(next => {
      setBubbleTask(next);
      setStateScore(Number(next?.state_score ?? stateScore));
    }).catch(() => {});
    setTimeout(() => {
      setActiveDraft(null);
      goTo('icon');
    }, 650);
  }, [goTo, stateScore]);

  const handleBubbleDiscardDraft = useCallback(async (draftId) => {
    const res = await api.discardDraft(draftId);
    setActiveDraft(res?.draft || null);
    setPendingDrafts(prev => prev.filter(d => d.id !== draftId));
    setTimeout(() => {
      setActiveDraft(null);
      goTo('icon');
    }, 650);
  }, [goTo]);

  const handleAISummaryClick = async () => {
    goTo('aiSummaryDisplay');
    setIsLoading(true);
    setSummaryData(null);
    try {
      const res = await api.getAISummary();
      setSummaryData(res);
    } catch (e) {
      console.error("Failed to get summary:", e);
      setSummaryData({ text: t('bubble.summaryError') });
    } finally {
      setIsLoading(false);
    }
  };

  /* ── Voice Recording Logic ───────────────────────────── */
  const recordingStartTime = useRef(0);

  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaRecorder.current = new MediaRecorder(stream, { mimeType: 'audio/webm' });
      audioChunks.current = [];
      mediaRecorder.current.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunks.current.push(e.data);
      };
      recordingStartTime.current = Date.now();
      mediaRecorder.current.start();
      setRecording(true);
      console.log('[Voice] Recording started at', recordingStartTime.current);
    } catch (e) {
      console.error("Microphone error:", e);
      alert("Could not access microphone.");
    }
  };

  const stopRecording = () => {
    if (!mediaRecorder.current) return;
    mediaRecorder.current.onstop = async () => {
      const stream = mediaRecorder.current?.stream;
      const stopTracks = () => stream?.getTracks().forEach(track => track.stop());
      const duration = Date.now() - recordingStartTime.current;
      const totalBytes = audioChunks.current.reduce((sum, c) => sum + c.size, 0);
      console.log('[Voice] Recording stopped. Duration:', duration, 'ms | Chunks:', audioChunks.current.length, '| Total bytes:', totalBytes);

      if (audioChunks.current.length === 0) {
        console.warn('[Voice] No audio chunks recorded');
        stopTracks();
        audioChunks.current = [];
        setRecording(false);
        return;
      }
      if (duration < 500) {
        console.warn('[Voice] Recording too short:', duration, 'ms');
        stopTracks();
        audioChunks.current = [];
        setRecording(false);
        alert('Recording too short — please hold the button longer.');
        return;
      }
      const audioBlob = new Blob(audioChunks.current, { type: 'audio/webm' });
      try {
        await submitVoiceTask(audioBlob);
      } finally {
        stopTracks();
        audioChunks.current = [];
      }
    };
    mediaRecorder.current.stop();
    setRecording(false);
  };

  const submitVoiceTask = async (audioBlob) => {
    setIsLoading(true);
    try {
      // FR-CAP-16: Voice capture always creates a TaskDraft, never writes directly to tasks.
      const result = await api.createVoiceDraft(audioBlob, 'voice');
      if (result?.draft) {
        setActiveDraft(result.draft);
        setPendingDrafts(prev => [result.draft, ...prev.filter(d => d.id !== result.draft.id)]);
        setTask({ title: '', duration: '', due: '', notes: '' });
        setAiText('');
        goTo('draft');
      }
    } catch (e) {
      console.error("Failed to create voice draft:", e);
      alert("Could not transcribe voice draft: " + (e?.response?.data?.detail || e.message));
    } finally {
      setIsLoading(false);
    }
  };

  /* ── Priority from due date ──────────────────────────── */
  const priority = calcPriority(task.due);
  const priorityMeta = PRIORITY_META[priority];

  /* ── Live DopaPal Orb state (UI/UX v1.2 §3: 9 states, 1 physics profile) ── */
  const sessionRunning = playSession?.stage === 'running' && !!playSession?.current;
  const orbOvertime = sessionRunning && playSession.current.remaining_seconds < 0;
  const showOrbTimer = view === 'icon' && sessionRunning;
  const liveOrbState = recording
    ? 'listening'
    : isLoading
      ? 'thinking'
      : orbOvertime
        ? 'error'
        : showOrbTimer
          ? 'timer'
          : sessionRunning
            ? 'working'
            : view === 'reward'
              ? 'done'
              : stateScore <= 15
                ? 'low-energy'
                : 'idle';
  const liveTimerMinutes = sessionRunning
    ? Math.max(0, Math.ceil((playSession.current.remaining_seconds || 0) / 60))
    : null;
  const liveTimerProgress = sessionRunning && playSession.current.original_minutes
    ? Math.max(0, Math.min(1, (playSession.current.remaining_seconds || 0) / (playSession.current.original_minutes * 60)))
    : 0.65;

  /* ── Render ──────────────────────────────────────────── */
  return (
    <div className="b-root" onMouseDownCapture={beginBubbleDrag}>
      {view === 'mood' && (
        <div className="b-panel b-panel--tall b-panel--mood" data-no-drag>
          <div className="b-status-row">
            <span className={stateDotClass} />
            <span>{t('bubble.morningCheckup')}</span>
            <button className="b-close" onClick={() => goTo(currentBlock ? 'task' : 'empty')}><CloseIcon /></button>
          </div>
          <div className="b-menu-title">{t('bubble.checkupQuestion')}</div>
          <div className="b-menu-options">
            {[
              { id: 'low', label: t('bubble.energyLow'), desc: t('bubble.energyLowDesc') },
              { id: 'medium', label: t('bubble.energyMedium'), desc: t('bubble.energyMediumDesc') },
              { id: 'high', label: t('bubble.energyHigh'), desc: t('bubble.energyHighDesc') },
            ].map(opt => (
              <button key={opt.id} className="b-menu-btn" onClick={() => saveMood(opt.id)}>
                <div className="b-menu-text">
                  <span className="b-menu-label">{opt.label}</span>
                  <span className="b-menu-desc">{opt.desc}</span>
                </div>
              </button>
            ))}
          </div>
          <button className="b-text-link" onClick={() => goTo(currentBlock ? 'task' : 'empty')}>{t('bubble.skipForNow')}</button>
        </div>
      )}

      {/* ━━━━━━━━ ORBITAL MENU ━━━━━━━━ */}
      {view === 'task' && currentBlock && (
        <div className="b-panel b-panel--tall b-panel--task" data-no-drag>
          <div className="b-status-row">
            <span className={stateDotClass} />
            <span>{t('bubble.rightNow')}</span>
            <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>
          </div>
          <div className={`b-category-chip b-category-chip--${taskCategory}`}>
            <span className="b-category-chip-dot" />
            <span>{taskCategoryLabel}</span>
          </div>
          <div className="b-task-sentence" dir="auto">{currentBlock.block_title || currentBlock.task_title}</div>
          <div className="b-task-meta">⏱ {tp('plural.minutes', currentBlock.duration_minutes)}</div>
          <button className="b-task-complete" onClick={completeCurrentBlock} disabled={isLoading}>{t('bubble.complete')}</button>
          {stateTier === 'high' && bonusBlock && (
            <div className="b-bonus-row">
              <span className="b-bonus-label">{t('bubble.bonus')}</span>
              <span className="b-bonus-text" dir="auto">{bonusBlock.block_title || bonusBlock.task_title}</span>
            </div>
          )}
          <div className="b-intake-row">
            <button className="b-mini-action" onClick={() => goTo('voice')}>{t('bubble.voice')}</button>
            <button className="b-mini-action" onClick={() => goTo('addMenu')}>{t('bubble.highlight')}</button>
            <button className="b-mini-action" disabled={isLoading} onClick={async () => {
              setIsLoading(true);
              try {
                await api.triggerOrbStuck({ sub_block_id: currentBlock.sub_block_id });
                const next = await api.getNextBubbleTask().catch(() => null);
                setBubbleTask(next);
              } finally {
                setIsLoading(false);
              }
            }}>{t('bubble.imStuck')}</button>
          </div>
          {doorAlertBanner && (
            <div style={{ marginTop: 6, padding: '6px 9px', borderRadius: 8, background: 'var(--color-error-banner-bg)', border: '1px solid var(--color-warning-underline)', color: 'var(--color-error-fg)', fontSize: 11, fontWeight: 600 }}>
              ⚠ {doorAlertBanner}
            </div>
          )}
          <div className="b-card-footer">
            <button
              className="b-mini-toggle"
              onClick={async () => {
                const next = !focusMode;
                setFocusMode(next);
                try {
                  const res = await api.setFocusMode(next, next ? 45 : null);
                  setFocusMode(Boolean(res?.focus_mode?.on));
                  const deliveredHd = (res?.delivered_interrupts || []).find(ev => ev.cls === 'hard_deadline');
                  if (deliveredHd) {
                    setActiveInterrupt(deliveredHd);
                    goTo('interrupt');
                  }
                } catch { }
              }}
            >
              {focusMode ? t('bubble.focusModeOn') : t('bubble.focusModeOff')}
            </button>
            {/* Bubble mini-player: only visible when audio is playing */}
            {activeMusic && activeMusic !== 'none' && (
              <div className={`b-mini-toggle b-mini-toggle--audio${audioMuted ? ' muted' : ''}`} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <button onClick={() => { /* no play/skip here, just show and stop */ }} style={{ background: 'transparent', border: 'none', padding: 0, cursor: 'default' }}><SpeakerIcon /></button>
                <button onClick={() => { goTo('icon'); if (IS_ELECTRON) window.electronAPI.openDashboard(); }} style={{ background: 'transparent', border: 'none', color: 'var(--text)', cursor: 'pointer' }}>{(() => {
                  const builtinNames = {
                    'music-brown-noise': t('audioLab.sound.brownNoise'),
                    'music-lofi': t('audioLab.sound.lofi'),
                    'music-rain': t('audioLab.sound.rain'),
                  };
                  const getMixLabel = () => {
                    if (typeof activeMusic === 'string' && activeMusic.startsWith('mix:')) {
                      try {
                        const mixes = JSON.parse(window.localStorage.getItem('dopaPal_customMixes') || '[]');
                        const mix = mixes.find(m => m.id === activeMusic.slice(4));
                        return mix?.name || activeMusic;
                      } catch (_err) {
                        return activeMusic;
                      }
                    }
                    return activeMusic;
                  };
                  const label = builtinNames[activeMusic] || getMixLabel();
                  return (label || '').length > 18 ? (label || '').slice(0, 17) + '…' : (label || '');
                })()}</button>
                <button onClick={() => { setActiveMusic('none'); localStorage.setItem('dopapal_active_music_v1', 'none'); }} style={{ background: 'transparent', border: 'none', color: 'var(--text3)', cursor: 'pointer' }} title={t('common.stop')}>■</button>
              </div>
            )}
          </div>
        </div>
      )}

      {view === 'reward' && (
        <div className="b-panel b-panel--tall b-panel--reward" data-no-drag>
          <div className="b-reward-glow">✓</div>
          <div className="b-menu-title">{t('bubble.completedTitle')}</div>
          <div className="b-menu-sub">{rewardCopy}</div>
        </div>
      )}

      {view === 'empty' && (
        <div className="b-panel b-panel--tall b-panel--empty" data-no-drag>
          <div className="b-status-row">
            <span className="b-state-dot b-state-dot--low" />
            <span>{t('bubble.needsNudge')}</span>
            <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>
          </div>
          <div className="b-category-chip b-category-chip--coral">
            <span className="b-category-chip-dot" />
            <span>{t('bubble.ambientSuggestion')}</span>
          </div>
          <div className="b-task-sentence">{t('bubble.emptyQueuePrompt')}</div>
          <button className="b-task-complete" onClick={() => goTo('addMenu')}>{t('bubble.addFromVoiceOrHighlight')}</button>
        </div>
      )}

      {(view === 'panel') && (
        <div className={`b-ow b-ow--${panelSide} b-ow--${panelAnim}`} data-no-drag>
          <button className="b-ob b-ob--0" data-label={t('bubble.orbitalHome')} id="btn-home" onClick={() => { goTo('icon'); if (IS_ELECTRON) window.electronAPI.openDashboard(); }}><HomeIcon /></button>
          <button className="b-ob b-ob--1" data-label={t('bubble.orbitalAddTask')} id="btn-add-task" onClick={() => goTo('addMenu')}><PlusIcon /></button>
          <button className="b-ob b-ob--2 b-ob--play" data-label={t('bubble.orbitalPlay')} id="btn-play" onClick={startPlayMode}><PlayIcon /></button>
        </div>
      )}

      {/* ━━━━━━━━ ADD TASK MENU ━━━━━━━━ */}
      {view === 'addMenu' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} data-no-drag>
          <button className="b-back" onClick={() => goTo('panel')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>

          <div className="b-menu-title">{t('bubble.newTask')}</div>
          <div className="b-menu-sub">{t('bubble.captureSub')}</div>

          <div className="b-menu-options">
            {/* Voice */}
            <button className="b-menu-btn" id="btn-voice" onClick={() => goTo('voice')}>
              <div className="b-menu-icon b-menu-icon--purple"><MicIcon /></div>
              <div className="b-menu-text">
                <span className="b-menu-label">{t('bubble.voiceMemo')}</span>
                <span className="b-menu-desc">{t('bubble.voiceMemoDesc')}</span>
              </div>
            </button>

            {/* AI Smart Input */}
            <button className="b-menu-btn" id="btn-ai-summary" onClick={() => goTo('aiSummary')}>
              <div className="b-menu-icon b-menu-icon--blue"><PenIcon /></div>
              <div className="b-menu-text">
                <span className="b-menu-label">{t('bubble.aiSmartInput')}</span>
                <span className="b-menu-desc">{t('bubble.aiSmartInputDesc')}</span>
              </div>
            </button>

            {/* Manual */}
            <button className="b-menu-btn b-menu-btn--primary" id="btn-manual" onClick={() => goTo('manual')}>
              <div className="b-menu-icon b-menu-icon--green"><ClipboardIcon /></div>
              <div className="b-menu-text">
                <span className="b-menu-label">{t('bubble.manualEntry')}</span>
                <span className="b-menu-desc">{t('bubble.manualEntryDesc')}</span>
              </div>
            </button>

            {pendingDrafts.length > 0 && (
              <button
                className="b-menu-btn"
                id="btn-resume-draft"
                onClick={() => {
                  setActiveDraft(pendingDrafts[0]);
                  goTo('draft');
                }}
              >
                <div className="b-menu-icon b-menu-icon--purple"><SparkleIcon /></div>
                <div className="b-menu-text">
                  <span className="b-menu-label">{t('bubble.resumeOpenDraft', { count: pendingDrafts.length })}</span>
                  <span className="b-menu-desc" dir="auto">{pendingDrafts[0].title}</span>
                </div>
              </button>
            )}
          </div>
        </div>
      )}

      {/* ━━━━━━━━ DRAFT REVIEW CARD (FR-CAP-03..16, UI/UX v1.4) ━━━━━━━━ */}
      {view === 'draft' && activeDraft && (
        <div className={`b-panel b-panel--tall b-panel--draft b-panel--${panelAnim}`} data-no-drag>
          <button className="b-back" onClick={() => goTo('addMenu')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>
          <div className="b-draft-scroll">
            <DraftCard
              draft={activeDraft}
              compact
              disabled={isLoading}
              onSyncDraft={handleBubbleSyncDraft}
              onConfirm={handleBubbleConfirmDraft}
              onDiscard={handleBubbleDiscardDraft}
            />
          </div>
        </div>
      )}

      {/* ━━━━━━━━ VOICE VIEW ━━━━━━━━ */}
      {view === 'voice' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} style={{ flexDirection: 'column', gap: 14 }} data-no-drag>
          <button className="b-back" onClick={() => goTo('addMenu')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>

          <div className="b-menu-title">{t('bubble.voiceInputTitle')}</div>
          <div className="b-menu-sub">{t('bubble.voiceInputSub')}</div>

          <button
            className={`b-voice-btn ${recording ? 'b-voice-btn--active' : ''}`}
            onMouseDown={startRecording}
            onMouseUp={stopRecording}
            onMouseLeave={() => { if (recording) stopRecording(); }}
            disabled={isLoading}
          >
            <MicIcon />
            {isLoading ? <span>{t('bubble.processingAi')}</span> : (recording ? <span>{t('bubble.recording')}</span> : <span>{t('bubble.holdToSpeak')}</span>)}
          </button>
        </div>
      )}

      {/* ━━━━━━━━ AI SUMMARY DISPLAY ━━━━━━━━ */}
      {view === 'aiSummaryDisplay' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} style={{ flexDirection: 'column', gap: 12 }} data-no-drag>
          <button className="b-back" onClick={() => goTo('panel')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>

          <div className="b-menu-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <SparkleIcon /> {t('bubble.aiSummary')}
          </div>

          <div style={{ flex: 1, overflowY: 'auto', padding: '10px 0', color: 'var(--text2)', fontSize: '14px', lineHeight: '1.6' }}>
            {isLoading ? (
              <div style={{ display: 'flex', justifyContent: 'center', padding: '20px' }}>
                <div style={{ color: 'var(--accent)' }}>{t('bubble.generatingSummary')}</div>
              </div>
            ) : (
              <div style={{ background: 'rgba(var(--glass-rgb),0.05)', padding: '15px', borderRadius: '12px', border: '1px solid rgba(var(--glass-rgb),0.1)' }}>
                {summaryData?.text}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ━━━━━━━━ AI SMART INPUT VIEW ━━━━━━━━ */}
      {view === 'aiSummary' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} style={{ flexDirection: 'column', gap: 12 }} data-no-drag>
          <button className="b-back" onClick={() => goTo('addMenu')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>

          <div className="b-menu-title">{t('bubble.captureThought')}</div>
          <div className="b-menu-sub">{t('bubble.captureThoughtSub')}</div>

          <textarea
            className="b-textarea"
            placeholder={t('bubble.captureThoughtPlaceholder')}
            value={aiText}
            onChange={e => setAiText(e.target.value)}
            rows={4}
            autoFocus
          />
          <button className="b-submit-btn" onClick={() => submitTask('ai')} disabled={isLoading || !aiText.trim()}>
            {isLoading ? t('bubble.drafting') : <><SparkleIcon /> {t('bubble.reviewDraft')}</>}
          </button>
        </div>
      )}

      {/* ━━━━━━━━ MANUAL FORM ━━━━━━━━ */}
      {view === 'manual' && (
        <div className={`b-panel b-panel--form b-panel--${panelAnim}`} data-no-drag>
          <button className="b-back" onClick={() => goTo('addMenu')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>

          <div className="b-menu-title">{t('bubble.newTask')}</div>

          <div className="b-form">
            {/* Title */}
            <div className="b-field">
              <label className="b-label">{t('bubble.taskTitle')}</label>
              <input className="b-input" placeholder={t('bubble.taskPlaceholder')}
                value={task.title}
                onChange={e => setTask(t => ({ ...t, title: e.target.value }))}
                autoFocus
              />
            </div>

            {/* Duration */}
            <div className="b-field">
              <label className="b-label">{t('bubble.duration')}</label>
              <input className="b-input"
                list="duration-options"
                placeholder={t('bubble.durationPlaceholder')}
                value={task.duration}
                onChange={e => setTask(t => ({ ...t, duration: e.target.value }))}
              />
              <datalist id="duration-options">
                <option value="15m" />
                <option value="30m" />
                <option value="45m" />
                <option value="1h" />
                <option value="2h" />
                <option value="half-day" />
                <option value="full-day" />
              </datalist>
            </div>

            {/* Due date */}
            <div className="b-field">
              <label className="b-label">{t('bubble.dueDate')}</label>
              <input className="b-input" type="date"
                value={task.due}
                min={new Date().toISOString().split('T')[0]}
                onChange={e => setTask(t => ({ ...t, due: e.target.value }))}
              />
            </div>

            {/* Priority - auto from due date */}
            {task.due && (
              <div className="b-priority-pill" style={{ borderColor: priorityMeta.color + '55', background: priorityMeta.color + '18' }}>
                <span className="b-priority-dot" style={{ background: priorityMeta.color }} />
                <span style={{ color: priorityMeta.color, fontWeight: 700, fontSize: 11 }}>
                  {priorityMeta.label}
                </span>
                <span className="b-priority-note">
                  {priority === 'focus' ? t('bubble.priorityFocus') :
                    priority === 'flow' ? t('bubble.priorityFlow') :
                      t('bubble.priorityRoutine')}
                </span>
              </div>
            )}

            {/* Notes */}
            <div className="b-field">
              <label className="b-label">{t('bubble.notes')} <span style={{ color: 'var(--text3)' }}>{t('common.optional')}</span></label>
              <textarea className="b-input b-textarea-sm" placeholder={t('bubble.notesExtraPlaceholder')} rows={2}
                value={task.notes}
                onChange={e => setTask(t => ({ ...t, notes: e.target.value }))}
              />
            </div>

            <button className="b-submit-btn" onClick={() => submitTask('manual')}
              disabled={isLoading || !task.title.trim()}>
              {isLoading ? t('bubble.drafting') : <><PlusIcon /> {t('bubble.reviewDraft')}</>}
            </button>
          </div>
        </div>
      )}

      {/* ━━━━━━━━ PLAY MODE ━━━━━━━━ */}
      {view === 'play' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} style={{ flexDirection: 'column', gap: 12 }} data-no-drag>
          <button className="b-back" onClick={() => goTo('panel')}><BackIcon /></button>
          <button className="b-close" onClick={() => { closePlayMode(); goTo('icon'); }}><CloseIcon /></button>

          <div className="b-menu-title">{t('bubble.playModeTitle')}</div>
          <div className="b-menu-sub">
            {playSession?.stage === 'setup'
              ? t('bubble.playSetupSub')
              : t('bubble.playRunSub')}
          </div>

          {playSession?.stage === 'setup' && playSession.queue?.length ? (
            <>
              <div className="b-play-clock-grid">
                <div className="b-play-clock-tile">
                  <span className="b-play-clock-label">{t('bubble.blocksLabel')}</span>
                  <strong>{playSession.queue.length}</strong>
                </div>
                <div className="b-play-clock-tile">
                  <span className="b-play-clock-label">{t('bubble.totalPlanned')}</span>
                  <strong>{formatClock(playSession.overallSeconds)}</strong>
                </div>
              </div>

              <div className="b-play-queue">
                {(() => {
                  const item = playSession.queue[0];
                  const index = 0;
                  return (
                    <div key={item.sub_block_id ?? index} className="b-play-queue-row b-play-queue-row--primary">
                      <div className="b-play-queue-main">
                        <div className="b-play-queue-title" dir="auto">{item.block_title || item.task_title}</div>
                        <div className="b-play-queue-meta" dir="auto">{item.block_title ? item.task_title : t('bubble.topPriorityBlock')}</div>
                      </div>
                      <div className="b-play-queue-controls">
                        <input
                          className="b-play-duration-input"
                          type="number"
                          min="1"
                          step="1"
                          value={playDraftDurations[String(item.sub_block_id ?? index)] ?? item.original_minutes}
                          onChange={e => updatePlayDuration(item.sub_block_id ?? index, e.target.value)}
                        />
                        <span className="b-play-queue-unit">{t('common.minShort')}</span>
                      </div>
                    </div>
                  );
                })()}
              </div>

              <div className="b-play-actions">
                <button className="b-submit-btn" onClick={beginPlayRun}>{t('common.start')}</button>
              </div>
            </>
          ) : playSession?.current ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'center', margin: '6px 0 8px' }}>
                <DopaPalOrb
                  state={orbOvertime ? 'error' : 'timer'}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  size={156}
                  reducedMotion={reducedMotion}
                  timerMinutes={liveTimerMinutes}
                  timerProgress={liveTimerProgress}
                  timerLabel={`${liveTimerMinutes} ${t('common.minShort')}`}
                />
              </div>

              <div className="b-play-current" style={{ textAlign: 'center' }}>
                <div className="b-play-current-title" dir="auto">{playSession.current.block_title || playSession.current.task_title}</div>
                <div className="b-play-current-meta" style={{ justifyContent: 'center' }}>
                  <span>{playSession.current.block_title ? playSession.current.task_title + " · " : ""}{tp('plural.minutes', playSession.current.original_minutes)}</span>
                </div>
              </div>

              <div className="b-play-actions">
                <button className="b-submit-btn" onClick={finishPlayBlock}>{t('common.done')}</button>
              </div>
            </>
          ) : playSummary ? (
            <>
              <div className="b-play-summary-card">
                <div className="b-play-summary-stat">
                  <span>{t('bubble.blocksLabel')}</span>
                  <strong>{playSummary.totalBlocks}</strong>
                </div>
                <div className="b-play-summary-stat">
                  <span>{t('bubble.baseExp')}</span>
                  <strong>{playSummary.totalBaseXp}</strong>
                </div>
                <div className="b-play-summary-stat">
                  <span>{t('bubble.bonusPenalty')}</span>
                  <strong>{playSummary.totalBonusXp - playSummary.totalPenalty}</strong>
                </div>
                <div className="b-play-summary-stat">
                  <span>{t('bubble.netExp')}</span>
                  <strong>{playSummary.netXp}</strong>
                </div>
              </div>
              <div className="b-play-summary-list" style={{ textAlign: 'center', padding: '16px' }}>
                <p style={{ color: 'var(--ink-primary, var(--text))', fontSize: '15px', fontWeight: 600 }}>{t('bubble.greatJob')}</p>
                <p style={{ color: 'var(--text3)', fontSize: '13px', marginTop: '4px' }}>{t('bubble.sessionDoneMsg')}</p>
              </div>
              <div className="b-play-actions">
                <button className="b-submit-btn" onClick={() => { setPlaySummary(null); startPlayMode(); }}>{t('bubble.replay')}</button>
              </div>
            </>
          ) : (
            <div className="b-play-empty">
              <p>{t('bubble.noActiveSession')}</p>
              <button className="b-submit-btn" onClick={startPlayMode}>{t('bubble.loadNextSession')}</button>
            </div>
          )}
        </div>
      )}

      {/* ━━━━━━━━ QUIET BUBBLE QUEUE (FR-INT-02, FR-INT-08, AC-INT-05) ━━━━━━━━ */}
      {view === 'queue' && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} data-no-drag>
          <button className="b-back" onClick={() => goTo('panel')}><BackIcon /></button>
          <button className="b-close" onClick={() => goTo('icon')}><CloseIcon /></button>
          <div className="b-menu-title">{t('bubble.waitingTitle', { count: bubbleQueueItems.length })}</div>
          <div className="b-menu-sub">{t('bubble.waitingSub')}</div>
          {bubbleQueueItems.length === 0 ? (
            <div className="b-menu-sub" style={{ padding: '12px 0' }}>{t('bubble.nothingWaiting')}</div>
          ) : (
            <div className="b-queue-list">
              {bubbleQueueItems.map(item => (
                <div key={item.item_id} className="b-queue-item">
                  <div className="b-queue-item-body">
                    <div className="b-queue-item-title" dir="auto">{item.title}</div>
                    {item.body && <div className="b-queue-item-sub" dir="auto">{item.body}</div>}
                  </div>
                  <button
                    type="button"
                    className="b-mini-toggle"
                    onClick={async () => {
                      await api.dismissBubbleQueueItem(item.item_id).catch(() => {});
                      setBubbleQueueItems(prev => prev.filter(x => x.item_id !== item.item_id));
                      setBubbleQueueCount(c => Math.max(0, c - 1));
                    }}
                  >
                    {t('bubble.dismiss')}
                  </button>
                </div>
              ))}
            </div>
          )}
          {bubbleQueueItems.length > 0 && (
            <button
              type="button"
              className="b-text-link"
              onClick={async () => {
                await api.clearBubbleQueue().catch(() => {});
                setBubbleQueueItems([]);
                setBubbleQueueCount(0);
              }}
            >
              {t('bubble.markAllSeen')}
            </button>
          )}
        </div>
      )}

      {/* ━━━━━━━━ HARD DEADLINE INTERRUPT (FR-INT-03, FR-INT-04, Table 23) ━━━━━━━━ */}
      {view === 'interrupt' && activeInterrupt && (
        <div className={`b-panel b-panel--tall b-panel--${panelAnim}`} data-no-drag>
          <button className="b-close" onClick={async () => {
            await api.actOnInterrupt(activeInterrupt.event_id, 'dismiss').catch(() => {});
            setActiveInterrupt(null);
            goTo('icon');
          }}><CloseIcon /></button>
          <div className="b-status-row">
            <span>{t('bubble.hardDeadline')}</span>
          </div>
          <div className="b-menu-title" dir="auto">{activeInterrupt.title}</div>
          <div className="b-menu-sub" dir="auto">{activeInterrupt.message}</div>
          <div className="b-intake-row">
            <button
              type="button"
              className="b-submit-btn"
              onClick={async () => {
                await api.actOnInterrupt(activeInterrupt.event_id, 'start_now').catch(() => {});
                setActiveInterrupt(null);
                startPlayMode();
              }}
            >
              {t('bubble.startItNow')}
            </button>
            <button
              type="button"
              className="b-mini-action"
              onClick={async () => {
                await api.actOnInterrupt(activeInterrupt.event_id, 'move').catch(() => {});
                setActiveInterrupt(null);
                goTo('icon');
              }}
            >
              {t('bubble.move')}
            </button>
          </div>
        </div>
      )}

      {/* ━━━━━━━━ SIDE BUBBLE: DOPAPAL ORB (UI/UX v1.4 §3, FR-THM-07..11, FR-INT-08) ━━━━━━━━ */}
      <div
        id="bubble-icon"
        className={`b-orb b-orb--character${view !== 'icon' ? ' b-orb--open' : ''}`}
        onMouseDownCapture={beginBubbleDrag}
        aria-label={`DopaPal (${orbMaterial}, ${orbPalette}, ${liveOrbState})`}
      >
        <DopaPalOrb
          state={liveOrbState}
          material={orbMaterial}
          paletteId={orbPalette}
          size={70}
          reducedMotion={reducedMotion}
          timerMinutes={liveTimerMinutes}
          timerProgress={liveTimerProgress}
          timerLabel={`${liveTimerMinutes} ${t('common.minShort')}`}
        />
        {bubbleQueueCount > 0 && (
          <button
            type="button"
            className="b-queue-count"
            data-no-drag
            title={t('bubble.waitingTooltip', { count: bubbleQueueCount })}
            onClick={async (e) => {
              e.stopPropagation();
              try {
                const res = await api.getBubbleQueue('waiting');
                setBubbleQueueItems(res?.items || []);
                setBubbleQueueCount(Number(res?.count ?? (res?.items || []).length));
              } catch { }
              goTo('queue');
            }}
          >
            {bubbleQueueCount}
          </button>
        )}
      </div>

    </div>
  );
}
