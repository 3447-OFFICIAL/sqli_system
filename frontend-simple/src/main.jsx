import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Route, Routes } from 'react-router';
import '@fontsource-variable/schibsted-grotesk';
import '@fontsource/ibm-plex-mono/400.css';
import '@fontsource/ibm-plex-mono/600.css';
import './index.css';
import { AuthProvider, RequireAuth } from './auth';
import PublicShell from './pages/PublicShell';
import Home from './pages/Home';
import Product from './pages/Product';
import Demo from './demo/Demo';
import { GuideIndex, Quickstart, OperatingModes, DecisionLogGuide } from './pages/Guides';
import Benchmarks from './benchmarks/Benchmarks';
import Status from './pages/Status';
import Login from './pages/Login';
import NotFound from './pages/NotFound';
import DashboardShell from './dashboard/Shell';
import Overview from './dashboard/Overview';
import Decisions from './dashboard/Decisions';
import Detail from './dashboard/Detail';
import Check from './dashboard/Check';
import System from './dashboard/System';

// Dashboard.PAGES in api/main.py lists these paths so that a refresh works in production.
createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route element={<PublicShell />}>
            <Route index element={<Home />} />
            <Route path="product" element={<Product />} />
            <Route path="demo" element={<Demo />} />
            <Route path="guides" element={<GuideIndex />} />
            <Route path="guides/quickstart" element={<Quickstart />} />
            <Route path="guides/operating-modes" element={<OperatingModes />} />
            <Route path="guides/decision-log" element={<DecisionLogGuide />} />
            <Route path="benchmarks" element={<Benchmarks />} />
            <Route path="status" element={<Status />} />
            <Route path="login" element={<Login />} />
            <Route path="*" element={<NotFound />} />
          </Route>
          <Route element={<RequireAuth />}>
            <Route path="dashboard" element={<DashboardShell />}>
              <Route index element={<Overview />} />
              <Route path="decisions" element={<Decisions />} />
              <Route path="decisions/:id" element={<Detail />} />
              <Route path="check" element={<Check />} />
              <Route path="system" element={<System />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Route>
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
