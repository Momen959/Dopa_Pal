import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

export const api = {
  // Tasks
  ingestTask: async (sourceText, sourceType = 'manual') => {
    const response = await apiClient.post('/tasks/ingest', {
      source_text: sourceText,
      source_type: sourceType,
    });
    return response.data;
  },
  createTask: async ({ title, deadline, estimatedHours = 2.0, interestTag = null, sourceType = 'manual' }) => {
    const response = await apiClient.post('/tasks/create', {
      title,
      deadline,
      estimated_hours: estimatedHours,
      interest_tag: interestTag,
      source_type: sourceType,
    });
    return response.data;
  },
  getTasks: async (status = null) => {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : '';
    const response = await apiClient.get(`/tasks${suffix}`);
    return response.data;
  },
  getTasksPaged: async ({ status = 'open', page = 1, pageSize = 25, search = '', provider = '', hardDeadline = null } = {}) => {
    const params = new URLSearchParams();
    params.set('status', status);
    params.set('page', String(page));
    params.set('page_size', String(pageSize));
    if (search && search.trim()) params.set('search', search.trim());
    if (provider && provider.trim()) params.set('provider', provider.trim());
    if (hardDeadline !== null) params.set('hard_deadline', hardDeadline ? 'true' : 'false');
    const response = await apiClient.get(`/tasks/paged?${params.toString()}`);
    return response.data;
  },
  getTasksHistory: async ({ page = 1, pageSize = 25, search = '' } = {}) => {
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(pageSize));
    if (search && search.trim()) params.set('search', search.trim());
    const response = await apiClient.get(`/tasks/history?${params.toString()}`);
    return response.data;
  },
  getTaskDetail: async (taskId) => {
    const response = await apiClient.get(`/tasks/${taskId}/detail`);
    return response.data;
  },
  proposeDeadlineChange: async (taskId, deadlineIso) => {
    const response = await apiClient.post(`/tasks/${taskId}/deadline-proposal`, { deadline: deadlineIso });
    return response.data;
  },
  proposeBlockChange: async (taskId, blockId, { title = null, durationMinutes = null, scheduledDate = null } = {}) => {
    const response = await apiClient.post(`/tasks/${taskId}/blocks/${blockId}/proposal`, {
      title,
      duration_minutes: durationMinutes,
      scheduled_date: scheduledDate,
    });
    return response.data;
  },
  confirmSpreadProposal: async (proposalId) => {
    const response = await apiClient.post(`/spread-proposals/${proposalId}/confirm`);
    return response.data;
  },
  cancelSpreadProposal: async (proposalId) => {
    const response = await apiClient.post(`/spread-proposals/${proposalId}/cancel`);
    return response.data;
  },
  moveTaskToTomorrow: async (taskId, reason = 'moved_to_tomorrow') => {
    const response = await apiClient.post(`/tasks/${taskId}/move-tomorrow`, { reason });
    return response.data;
  },
  retryTaskPropagation: async (taskId) => {
    const response = await apiClient.post(`/tasks/${taskId}/retry-propagation`);
    return response.data;
  },
  updatePacing: async (taskId, date) => {
    const response = await apiClient.patch(`/tasks/${taskId}`, { deadline: date });
    return response.data;
  },
  completeTask: async (taskId, { markRemainingBlocks = null, actualCost = null } = {}) => {
    const body = {};
    if (markRemainingBlocks !== null) body.mark_remaining_blocks = markRemainingBlocks;
    if (actualCost !== null) body.actual_cost = actualCost;
    const response = await apiClient.post(`/tasks/${taskId}/complete`, body);
    return response.data;
  },
  deleteTask: async (taskId) => {
    const response = await apiClient.delete(`/tasks/${taskId}`);
    return response.data;
  },
  updateTask: async (taskId, data) => {
    const response = await apiClient.patch(`/tasks/${taskId}`, data);
    return response.data;
  },

  // Bubble interactions
  getNextBubbleTask: async () => {
    const response = await apiClient.get('/bubble/next');
    return response.data;
  },
  completeSubBlock: async (subBlockId, actualCost = null) => {
    const body = actualCost !== null ? { actual_cost: actualCost } : {};
    const response = await apiClient.post(`/sub-blocks/${subBlockId}/complete`, body);
    return response.data;
  },
  undoSubBlock: async (subBlockId) => {
    const response = await apiClient.post(`/sub-blocks/${subBlockId}/undo`);
    return response.data;
  },
  updateSubBlock: async (subBlockId, data) => {
    const response = await apiClient.patch(`/sub-blocks/${subBlockId}`, data);
    return response.data;
  },
  getAISummary: async () => {
    const response = await apiClient.get('/bubble/summary');
    return response.data;
  },

  // State / Morning routine
  submitMood: async (moodScore) => {
    const response = await apiClient.post('/state/log', { mood_score: moodScore });
    return response.data;
  },

  // User settings & Flow 11 Settings (SRS v1.4 FR-SET-01..09)
  getUserSettings: async () => {
    const response = await apiClient.get('/user/settings');
    return response.data;
  },
  updateUserSettings: async (settings) => {
    const response = await apiClient.patch('/user/settings', settings);
    return response.data;
  },
  getSettings: async () => {
    const response = await apiClient.get('/settings');
    return response.data;
  },
  updateSettings: async (settings) => {
    const response = await apiClient.patch('/settings', settings);
    return response.data;
  },
  getStorageInfo: async () => {
    const response = await apiClient.get('/settings/storage');
    return response.data;
  },
  moveStorage: async ({ target, confirm = false }) => {
    const response = await apiClient.post('/settings/storage/move', { target, confirm });
    return response.data;
  },
  exportAccountData: async () => {
    const response = await apiClient.get('/settings/export');
    return response.data;
  },
  getDeletionPreview: async () => {
    const response = await apiClient.get('/settings/deletion-preview');
    return response.data;
  },
  deleteAccount: async ({ confirm = false, confirmationPhrase = '' }) => {
    const response = await apiClient.post('/settings/delete-account', {
      confirm,
      confirmation_phrase: confirmationPhrase,
    });
    return response.data;
  },

  // Integrations
  getIntegrationsStatus: async () => {
    const response = await apiClient.get('/integrations/status');
    return response.data;
  },
  getIntegrationStatus: async (provider) => {
    const response = await apiClient.get(`/integrations/status/${provider}`);
    return response.data;
  },
  configureIntegration: async ({ provider, accessToken, refreshToken, expiresInSeconds = 3600, settings = {} }) => {
    const response = await apiClient.post('/integrations/config', {
      provider,
      access_token: accessToken,
      refresh_token: refreshToken || null,
      expires_in_seconds: expiresInSeconds,
      settings,
    });
    return response.data;
  },

  // Assistant Chat & Action Confirmations
  sendChatMessage: async (messages, mode = 'auto') => {
    const response = await apiClient.post('/chat', { messages, mode });
    return response.data;
  },
  getChatHistory: async (limit = 30) => {
    const response = await apiClient.get(`/chat/history?limit=${limit}`);
    return response.data;
  },
  getPendingAgentActions: async () => {
    const response = await apiClient.get('/chat/actions/pending');
    return response.data;
  },
  confirmAgentAction: async (actionId) => {
    const response = await apiClient.post(`/chat/actions/${actionId}/confirm`);
    return response.data;
  },
  cancelAgentAction: async (actionId) => {
    const response = await apiClient.post(`/chat/actions/${actionId}/cancel`);
    return response.data;
  },

  // Flow 5: Assistant Atomic Proposals & Inbox (SRS v1.4 FR-AST-01..09)
  getAssistantProposals: async (includeHistory = false) => {
    const response = await apiClient.get(
      `/assistant/proposals?include_history=${includeHistory ? 'true' : 'false'}`
    );
    return response.data;
  },
  createAssistantProposal: async ({ items, summary = null, expiresInHours = 24.0 }) => {
    const response = await apiClient.post('/assistant/proposals', {
      items,
      summary,
      expires_in_hours: expiresInHours,
    });
    return response.data;
  },
  acceptAssistantProposal: async (proposalId) => {
    const response = await apiClient.post(`/assistant/proposals/${proposalId}/accept`);
    return response.data;
  },
  editAssistantProposal: async (proposalId, payload) => {
    const response = await apiClient.post(`/assistant/proposals/${proposalId}/edit`, payload);
    return response.data;
  },
  cancelAssistantProposal: async (proposalId) => {
    const response = await apiClient.post(`/assistant/proposals/${proposalId}/cancel`);
    return response.data;
  },

  // Capture Drafts (SRS v1.2 Flow 1, FR-CAP-01..17)
  getDrafts: async (status = 'draft') => {
    const response = await apiClient.get(`/drafts?status=${encodeURIComponent(status)}`);
    return response.data;
  },
  createDraft: async ({ rawText, sourceType = 'manual', sourceMessageId = null, title = null, deadline = null, estimatedHours = null, intensityClass = null }) => {
    const response = await apiClient.post('/drafts', {
      raw_text: rawText,
      source_type: sourceType,
      source_message_id: sourceMessageId,
      title,
      deadline,
      estimated_hours: estimatedHours,
      intensity_class: intensityClass,
    });
    return response.data;
  },
  createVoiceDraft: async (audioBlob, sourceType = 'voice') => {
    const form = new FormData();
    form.append('file', audioBlob, 'voice_recording.webm');
    form.append('source_type', sourceType);
    const response = await apiClient.post('/drafts/voice', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },
  updateDraft: async (draftId, data) => {
    const response = await apiClient.patch(`/drafts/${draftId}`, data);
    return response.data;
  },
  confirmDraft: async (draftId, allowNoDeadline = false) => {
    const response = await apiClient.post(`/drafts/${draftId}/confirm`, {
      allow_no_deadline: allowNoDeadline,
    });
    return response.data;
  },
  discardDraft: async (draftId) => {
    const response = await apiClient.post(`/drafts/${draftId}/discard`);
    return response.data;
  },

  // Flow 2: The Day (SRS v1.4 FR-DAY-01..22)
  getDayToday: async () => {
    const response = await apiClient.get('/day/today');
    return response.data;
  },
  updateRankingWeights: async (weights) => {
    const response = await apiClient.patch('/day/weights', weights);
    return response.data;
  },
  getDayCheckup: async () => {
    const response = await apiClient.get('/day/checkup');
    return response.data;
  },
  submitDayCheckup: async ({ answerText = null, level = null, balanceOverride = null, useLlm = true }) => {
    const response = await apiClient.post('/day/checkup', {
      answer_text: answerText,
      level,
      balance_override: balanceOverride,
      use_llm: useLlm,
    });
    return response.data;
  },
  confirmDayResizeProposal: async (proposalId) => {
    const response = await apiClient.post(`/day/checkup/proposals/${proposalId}/confirm`);
    return response.data;
  },
  cancelDayResizeProposal: async (proposalId) => {
    const response = await apiClient.post(`/day/checkup/proposals/${proposalId}/cancel`);
    return response.data;
  },
  completeTaskWithCost: async (taskId, actualCost = null) => {
    const response = await apiClient.post(`/day/complete-task/${taskId}`, {
      actual_cost: actualCost,
    });
    return response.data;
  },
  completeBlockWithCost: async (subBlockId, actualCost = null) => {
    const response = await apiClient.post(`/day/complete-block/${subBlockId}`, {
      actual_cost: actualCost,
    });
    return response.data;
  },
  getDayCloseout: async () => {
    const response = await apiClient.get('/day/closeout');
    return response.data;
  },
  continueDayFromCloseout: async (extraEnergy = 25) => {
    const response = await apiClient.post('/day/closeout/continue', {
      extra_energy: extraEnergy,
    });
    return response.data;
  },
  acceptDayCloseout: async () => {
    const response = await apiClient.post('/day/closeout/accept');
    return response.data;
  },

  // Flow 3: Interruptions (SRS v1.4 FR-INT-01..10, server-persisted Focus Mode & Quiet Queue)
  getInterruptState: async () => {
    const response = await apiClient.get('/interrupts/state');
    return response.data;
  },
  evaluateInterrupts: async () => {
    const response = await apiClient.post('/interrupts/evaluate');
    return response.data;
  },
  getNotificationPreferences: async () => {
    const response = await apiClient.get('/interrupts/preferences');
    return response.data;
  },
  updateNotificationPreferences: async (prefs) => {
    const response = await apiClient.patch('/interrupts/preferences', prefs);
    return response.data;
  },
  getFocusMode: async () => {
    const response = await apiClient.get('/interrupts/focus-mode');
    return response.data;
  },
  setFocusMode: async (on, durationMinutes = null) => {
    const response = await apiClient.post('/interrupts/focus-mode', {
      on,
      duration_minutes: durationMinutes,
    });
    return response.data;
  },
  getBubbleQueue: async (status = 'waiting') => {
    const response = await apiClient.get(`/interrupts/queue?status=${encodeURIComponent(status)}`);
    return response.data;
  },
  dismissBubbleQueueItem: async (itemId) => {
    const response = await apiClient.post(`/interrupts/queue/${itemId}/dismiss`);
    return response.data;
  },
  clearBubbleQueue: async () => {
    const response = await apiClient.post('/interrupts/queue/clear');
    return response.data;
  },
  actOnInterrupt: async (eventId, action = 'dismiss') => {
    const response = await apiClient.post(`/interrupts/events/${eventId}/act`, { action });
    return response.data;
  },

  // Flow 4: The Daily Sync Queue (SRS v1.4 FR-SYN-01..13)
  getSyncQueue: async (order = null) => {
    const suffix = order ? `?order=${encodeURIComponent(order)}` : '';
    const response = await apiClient.get(`/sync/queue${suffix}`);
    return response.data;
  },
  getSyncQueueSummary: async () => {
    const response = await apiClient.get('/sync/queue/summary');
    return response.data;
  },
  updateSyncQueueOrder: async (order) => {
    const response = await apiClient.patch('/sync/queue/order', { order });
    return response.data;
  },
  runSyncQueueNow: async () => {
    const response = await apiClient.post('/sync/queue/run');
    return response.data;
  },
  keepSyncQueueItem: async (itemId) => {
    const response = await apiClient.post(`/sync/queue/${itemId}/keep`);
    return response.data;
  },
  dismissSyncQueueItem: async (itemId, reason) => {
    const response = await apiClient.post(`/sync/queue/${itemId}/dismiss`, { reason });
    return response.data;
  },

  // Focus Orb (Phase 1 & Phase 2)
  getOrbState: async (deviceId = null) => {
    const suffix = deviceId ? `?device_id=${deviceId}` : '';
    const response = await apiClient.get(`/orb/state${suffix}`);
    return response.data;
  },
  getOrbDevices: async () => {
    const response = await apiClient.get('/orb/devices');
    return response.data;
  },
  pairOrbDevice: async (name = 'Focus Orb', deviceType = 'focus_orb') => {
    const response = await apiClient.post('/orb/devices/pair', { name, device_type: deviceType });
    return response.data;
  },
  updateOrbDevice: async (deviceId, data) => {
    const response = await apiClient.patch(`/orb/devices/${deviceId}`, data);
    return response.data;
  },
  startOrbSession: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/start', payload);
    return response.data;
  },
  completeOrbStep: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/complete', payload);
    return response.data;
  },
  triggerOrbStuck: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/stuck', payload);
    return response.data;
  },
  triggerOrbHelp: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/help', payload);
    return response.data;
  },
  nextOrbStep: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/next', payload);
    return response.data;
  },
  extendOrbTime: async (payload = { extra_minutes: 5 }) => {
    const response = await apiClient.post('/orb/session/extend', payload);
    return response.data;
  },
  triggerOrbOvertime: async () => {
    const response = await apiClient.post('/orb/session/overtime');
    return response.data;
  },
  pauseOrbSession: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/pause', payload);
    return response.data;
  },
  resumeOrbSession: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/resume', payload);
    return response.data;
  },
  endOrbSession: async (payload = {}) => {
    const response = await apiClient.post('/orb/session/end', payload);
    return response.data;
  },
  sendOrbVoiceCommand: async (payload = {}) => {
    const response = await apiClient.post('/orb/voice-command', payload);
    return response.data;
  },
  sendOrbButton: async (button, deviceId = null, action = 'short') => {
    const response = await apiClient.post('/orb/button', { button, device_id: deviceId, action });
    return response.data;
  },
  sendOrbPresence: async (detected, deviceId = null) => {
    const response = await apiClient.post('/orb/presence', { detected, device_id: deviceId });
    return response.data;
  },
  uploadOrbVoice: async (blobOrFile, audioFormat = 'auto', sampleRate = 16000) => {
    const form = new FormData();
    form.append('file', blobOrFile, audioFormat === 'pcm16' ? 'orb_voice.pcm' : 'orb_voice.webm');
    form.append('audio_format', audioFormat);
    form.append('sample_rate', String(sampleRate));
    const response = await apiClient.post('/orb/voice', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },
  getChecklist: async () => {
    const response = await apiClient.get('/orb/checklist');
    return response.data;
  },
  createChecklistItem: async (data) => {
    const response = await apiClient.post('/orb/checklist', data);
    return response.data;
  },
  updateChecklistItem: async (itemId, data) => {
    const response = await apiClient.patch(`/orb/checklist/${itemId}`, data);
    return response.data;
  },
  deleteChecklistItem: async (itemId) => {
    const response = await apiClient.delete(`/orb/checklist/${itemId}`);
    return response.data;
  },
  resetChecklist: async () => {
    const response = await apiClient.post('/orb/checklist/reset');
    return response.data;
  },
  scanRfidTag: async (rfidUid) => {
    const response = await apiClient.post('/orb/rfid-scan', { rfid_uid: rfidUid });
    return response.data;
  },
  getOrbDoorState: async () => {
    const response = await apiClient.get('/orb/door-state');
    return response.data;
  },
  sendDoorEvent: async (eventType = 'door_opened') => {
    const response = await apiClient.post('/orb/door-event', { event_type: eventType });
    return response.data;
  },

  // Rewards / Shop
  getUnlockedRewards: async () => {
    const response = await apiClient.get('/rewards/unlocked');
    return response.data;
  },
  getVaultDrops: async () => {
    const response = await apiClient.get('/rewards/vault');
    return response.data;
  },
  purchaseReward: async (type, itemId, metadata = {}) => {
    const response = await apiClient.post('/rewards/purchase', {
      type,
      item_id: itemId,
      metadata,
    });
    return response.data;
  },

  // Generic HTTP helpers (used by sync settings, etc.)
  get: async (url) => {
    const response = await apiClient.get(url);
    return response.data;
  },
  post: async (url, data) => {
    const response = await apiClient.post(url, data);
    return response.data;
  },
  put: async (url, data) => {
    const response = await apiClient.put(url, data);
    return response.data;
  },
  delete: async (url) => {
    const response = await apiClient.delete(url);
    return response.data;
  },
};

export default api;
