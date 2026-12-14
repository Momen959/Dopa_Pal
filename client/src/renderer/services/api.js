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
  getTasks: async () => {
    const response = await apiClient.get('/tasks');
    return response.data;
  },
  updatePacing: async (taskId, date) => {
    const response = await apiClient.patch(`/tasks/${taskId}`, { deadline: date });
    return response.data;
  },
  completeTask: async (taskId) => {
    const response = await apiClient.post(`/tasks/${taskId}/complete`);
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
  completeSubBlock: async (subBlockId) => {
    const response = await apiClient.post(`/sub-blocks/${subBlockId}/complete`);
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

  // User settings
  getUserSettings: async () => {
    const response = await apiClient.get('/user/settings');
    return response.data;
  },
  updateUserSettings: async (settings) => {
    const response = await apiClient.patch('/user/settings', settings);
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
  extendOrbTime: async (payload = { extra_minutes: 5 }) => {
    const response = await apiClient.post('/orb/session/extend', payload);
    return response.data;
  },
  triggerOrbOvertime: async () => {
    const response = await apiClient.post('/orb/session/overtime');
    return response.data;
  },
  sendOrbButton: async (button, deviceId = null) => {
    const response = await apiClient.post('/orb/button', { button, device_id: deviceId });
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
