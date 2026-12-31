import React from 'react';
import ReactDOM from 'react-dom/client';

// Self-hosted variable fonts (offline Electron bundle — zero Google Fonts links)
import '@fontsource-variable/fraunces/standard.css';
import '@fontsource-variable/fraunces/standard-italic.css';
import '@fontsource-variable/ibm-plex-sans/wght.css';
import '@fontsource-variable/ibm-plex-sans/wght-italic.css';
import '@fontsource-variable/cairo/wght.css';

// Authoritative design tokens imported BEFORE every other stylesheet (Flow 8 Phase 1)
import './styles/tokens.css';
import './styles/index.css';

import App from './App';

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
