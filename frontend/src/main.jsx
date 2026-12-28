import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router';

import Layout from './shared/ui/Layout';
import Account from './features/auth/Account';
import Placeholder from './shared/ui/Placeholder';
import Workspace from './features/workspace/Workspace';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter basename="/app">
      <Routes>
        <Route element={<Layout />}>
          <Route path="workspace" element={<Workspace />} />
          <Route path="lab" element={<Placeholder title="성분 랩실" spec="S07 ~ S11" />} />
          <Route path="report" element={<Placeholder title="기획서 작성" spec="S12 ~ S13" />} />
          <Route path="manage" element={<Placeholder title="결과물 관리" spec="S14 ~ S15" />} />
          <Route path="account" element={<Account />} />
          <Route path="*" element={<Navigate to="/workspace" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
