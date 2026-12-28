const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  getWindowPosition: ()  => ipcRenderer.invoke('get-window-position'),
  setWindowPosition: (x, y) => ipcRenderer.send('set-window-position', x, y),
  moveWindow     : (dx, dy) => ipcRenderer.send('move-window', dx, dy),
  resizeBubble   : (w, h)   => ipcRenderer.send('resize-bubble', w, h),
  openDashboard  : ()       => ipcRenderer.send('open-dashboard'),
  closeDashboard : ()       => ipcRenderer.send('close-dashboard'),
  maximizeDashboard: ()     => ipcRenderer.send('maximize-dashboard'),
  minimizeDashboard: ()     => ipcRenderer.send('minimize-dashboard'),
  createTask     : (payload)    => ipcRenderer.invoke('create-task', payload),
  updateTask     : (id, payload) => ipcRenderer.invoke('update-task', id, payload),
  ingestTask     : (payload)    => ipcRenderer.invoke('ingest-task', payload),
  ingestVoiceTask: (audioBuffer)=> ipcRenderer.invoke('ingest-voice-task', audioBuffer),
  openBubbleAddMenu: () => ipcRenderer.send('open-bubble-add-menu'),
  stopBubbleDrag: () => ipcRenderer.send('stop-bubble-drag'),
  onDashboardRefresh: (callback) => {
    const handler = (_e, ...args) => callback(...args);
    ipcRenderer.on('dashboard-refresh', handler);
    return () => ipcRenderer.removeListener('dashboard-refresh', handler);
  },
  onOpenAddMenu: (callback) => {
    const handler = (_e, ...args) => callback(...args);
    ipcRenderer.on('open-add-menu', handler);
    return () => ipcRenderer.removeListener('open-add-menu', handler);
  },
  onOpenDraft: (callback) => {
    const handler = (_e, draft) => callback(draft);
    ipcRenderer.on('open-draft', handler);
    return () => ipcRenderer.removeListener('open-draft', handler);
  },
  setIgnoreMouse: (ignore) => ipcRenderer.send('set-ignore-mouse', ignore),
  startGoogleOAuth: () => ipcRenderer.invoke('start-google-oauth'),
  startNotionOAuth: () => ipcRenderer.invoke('start-notion-oauth'),
  startJiraOAuth: () => ipcRenderer.invoke('start-jira-oauth'),
  localStoreStatus: (accountId) => ipcRenderer.invoke('local-store-status', accountId),
  localStoreWrite: (accountId, bundleObj) => ipcRenderer.invoke('local-store-write', accountId, bundleObj),
  localStoreRead: (accountId) => ipcRenderer.invoke('local-store-read', accountId),
  localStoreDelete: (accountId, removeKey = true) => ipcRenderer.invoke('local-store-delete', accountId, removeKey),
});
