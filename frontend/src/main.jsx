import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router';

import Layout from './shared/ui/Layout';
import Lab from './features/ingredient-lab/Lab';
import Manage from './features/deliverables/Manage';
import Report from './features/reports/Report';
import Workspace from './features/workspace/Workspace';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter basename="/app">
      <Routes>
        <Route element={<Layout />}>
          <Route path="workspace" element={<Workspace />} />
          <Route path="lab" element={<Lab />} />
          <Route path="report" element={<Report />} />
          <Route path="manage" element={<Manage />} />
          <Route path="account" element={<Navigate to="/workspace?tab=account" replace />} />
          <Route path="*" element={<Navigate to="/workspace" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
