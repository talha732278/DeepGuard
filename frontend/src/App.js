import { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Landing from './pages/Landing';
import Login from './pages/Login';
import Signup from './pages/Signup';
import VerifyEmail from './pages/VerifyEmail';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import Transparency from './pages/Transparency';
import Verify from './pages/Verify';
import DashboardShell from './components/DashboardShell';
import Overview from './pages/dashboard/Overview';
import ImageCheck from './pages/dashboard/ImageCheck';
import VideoCheck from './pages/dashboard/VideoCheck';
import AudioCheck from './pages/dashboard/AudioCheck';
import FactCheck from './pages/dashboard/FactCheck';
import GeoLocation from './pages/dashboard/GeoLocation';
import History from './pages/dashboard/History';
import Plans from './pages/dashboard/Plans';
import Account from './pages/dashboard/Account';
import Team from './pages/dashboard/Team';
import AcceptInvite from './pages/AcceptInvite';
import Pricing from './pages/Pricing';

function App() {
  const [isLoggedIn, setIsLoggedIn] = useState(!!localStorage.getItem('token'));

  useEffect(() => {
    const checkAuth = () => setIsLoggedIn(!!localStorage.getItem('token'));
    window.addEventListener('storage', checkAuth);
    return () => window.removeEventListener('storage', checkAuth);
  }, []);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Landing isLoggedIn={isLoggedIn} />} />
        <Route path="/login" element={<Login onLogin={() => setIsLoggedIn(true)} />} />
        <Route path="/signup" element={<Signup />} />
        <Route path="/verify-email" element={<VerifyEmail />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/transparency" element={<Transparency />} />
        <Route path="/pricing" element={<Pricing isLoggedIn={isLoggedIn} />} />
        <Route path="/accept-invite" element={<AcceptInvite isLoggedIn={isLoggedIn} />} />
        <Route path="/verify/:caseId" element={<Verify />} />
        <Route
          path="/dashboard"
          element={isLoggedIn ? <DashboardShell onLogout={() => setIsLoggedIn(false)} /> : <Navigate to="/login" />}
        >
          <Route index element={<Overview />} />
          <Route path="image" element={<ImageCheck />} />
          <Route path="video" element={<VideoCheck />} />
          <Route path="audio" element={<AudioCheck />} />
          <Route path="factcheck" element={<FactCheck />} />
          <Route path="geolocation" element={<GeoLocation />} />
          <Route path="history" element={<History />} />
          <Route path="plans" element={<Plans />} />
          <Route path="account" element={<Account />} />
          <Route path="team" element={<Team />} />
        </Route>
        <Route path="*" element={<Navigate to="/" />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;