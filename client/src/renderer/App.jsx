import React from 'react';
import { HashRouter, Routes, Route } from 'react-router-dom';
import AuthGate  from './components/Auth/AuthGate';
import Bubble    from './components/Bubble/Bubble';
import Dashboard from './components/Dashboard/Dashboard';
import { LanguageProvider } from './contexts/LanguageContext';
import { ThemeProvider } from './contexts/ThemeContext';

const App = () => (
  <ThemeProvider>
    <LanguageProvider>
      <AuthGate>
        <HashRouter>
          <Routes>
            <Route path="/"          element={<Bubble    />} />
            <Route path="/dashboard" element={<Dashboard />} />
          </Routes>
        </HashRouter>
      </AuthGate>
    </LanguageProvider>
  </ThemeProvider>
);

export default App;
