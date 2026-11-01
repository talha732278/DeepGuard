import axios from 'axios';

// Create React App only embeds env vars prefixed REACT_APP_ into the
// build, and only at build time — set REACT_APP_API_URL when building
// for production (e.g. in Vercel's project settings) to point at the
// real deployed backend instead of localhost.
export const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';

export const signup = (email, username, password) =>
  axios.post(`${API_URL}/signup`, { email, username, password });

export const verifyEmail = (token) =>
  axios.post(`${API_URL}/verify-email`, { token });

export const resendVerification = (email) =>
  axios.post(`${API_URL}/resend-verification`, { email });

export const forgotPassword = (email) =>
  axios.post(`${API_URL}/forgot-password`, { email });

export const resetPassword = (token, newPassword) =>
  axios.post(`${API_URL}/reset-password`, { token, new_password: newPassword });

export const login = async (email, password) => {
  const form = new URLSearchParams();
  form.append('username', email);
  form.append('password', password);
  const res = await axios.post(`${API_URL}/login`, form);
  localStorage.setItem('token', res.data.access_token);
  return res.data;
};

const authHeader = () => ({
  headers: { Authorization: `Bearer ${localStorage.getItem('token')}` }
});

export const analyzeImage = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return axios.post(`${API_URL}/analyze/image`, formData, authHeader());
};

export const analyzeVideo = (file, detectionType) => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('detection_type', detectionType);
  return axios.post(`${API_URL}/analyze/video`, formData, authHeader());
};

export const analyzeAudio = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return axios.post(`${API_URL}/analyze/audio`, formData, authHeader());
};

export const factCheck = (claim, uploadId, file) => {
  const formData = new FormData();
  formData.append('claim', claim);
  if (uploadId != null) formData.append('upload_id', uploadId);
  if (file) formData.append('file', file);
  return axios.post(`${API_URL}/fact-check`, formData, authHeader());
};

export const getRecentFactChecks = () =>
  axios.get(`${API_URL}/fact-checks/recent`, authHeader());

export const geolocate = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return axios.post(`${API_URL}/geolocate`, formData, authHeader());
};

export const verifyGeolocation = (geolocationId) =>
  axios.post(`${API_URL}/geolocate/${geolocationId}/verify`, null, authHeader());

export const getRecentGeolocations = () =>
  axios.get(`${API_URL}/geolocations/recent`, authHeader());

// Pull FastAPI's error detail out of a failed request, falling back to a
// generic message — used so real backend errors (invalid file, wrong
// category, etc.) reach the user instead of a silent/generic failure.
export const getErrorMessage = (err, fallback = 'Something went wrong. Please try again.') => {
  const detail = err.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  // FastAPI validation errors (422) send `detail` as a list of
  // {loc, msg, type} objects, not a string — rendering that directly
  // crashes React ("Objects are not valid as a React child").
  if (Array.isArray(detail) && detail.length) {
    const messages = detail.map((d) => (typeof d === 'string' ? d : d?.msg)).filter(Boolean);
    if (messages.length) return messages.join(', ');
  }
  return fallback;
};

export const checkDuplicate = (fileHash, mediaType, detectionType) =>
  axios.post(
    `${API_URL}/check-duplicate`,
    { file_hash: fileHash, media_type: mediaType, detection_type: detectionType },
    authHeader()
  );

export const getMyUploads = () => axios.get(`${API_URL}/my-uploads`, authHeader());

export const getMyStats = () => axios.get(`${API_URL}/me/stats`, authHeader());

export const getMyCredits = () => axios.get(`${API_URL}/me/credits`, authHeader());

// Public catalogue (no auth) -- the same table the backend validates checkout against.
export const getBillingPlans = () => axios.get(`${API_URL}/billing/plans`);

export const getMyBilling = () => axios.get(`${API_URL}/me/billing`, authHeader());

// body: { kind: 'subscription', plan, interval } or { kind: 'topup', pack }.
// Resolves to { url } -- the Stripe-hosted checkout page to send the user to.
export const createCheckout = (body) => axios.post(`${API_URL}/billing/checkout`, body, authHeader());

// Account & billing page.
export const getCreditHistory = (limit = 50) => axios.get(`${API_URL}/me/credits/history`, { ...authHeader(), params: { limit } });
export const getPaymentMethod = () => axios.get(`${API_URL}/me/payment-method`, authHeader());
export const cancelSubscription = () => axios.post(`${API_URL}/billing/cancel`, null, authHeader());
export const resumeSubscription = () => axios.post(`${API_URL}/billing/resume`, null, authHeader());
export const cancelPendingChange = () => axios.delete(`${API_URL}/billing/pending-change`, authHeader());
export const changePlan = (plan, interval) => axios.post(`${API_URL}/billing/change-plan`, { plan, interval }, authHeader());
// Resolves to { url } -- Stripe's hosted page for updating the card.
export const createPortalSession = () => axios.post(`${API_URL}/billing/portal`, null, authHeader());

// Team workspaces.
export const getTeam = () => axios.get(`${API_URL}/team`, authHeader());
export const createTeam = (name) => axios.post(`${API_URL}/team`, { name }, authHeader());
export const inviteToTeam = (email) => axios.post(`${API_URL}/team/invitations`, { email }, authHeader());
export const revokeTeamInvitation = (id) => axios.delete(`${API_URL}/team/invitations/${id}`, authHeader());
// No auth: the accept page needs this before the person has logged in.
export const previewTeamInvitation = (token) => axios.get(`${API_URL}/team/invitations/preview`, { params: { token } });
export const acceptTeamInvitation = (token) => axios.post(`${API_URL}/team/invitations/accept`, { token }, authHeader());
// monthlyCap: whole number of credits per month, 0 = may not spend, null = no limit
export const setMemberLimit = (userId, monthlyCap) => axios.patch(`${API_URL}/team/members/${userId}`, { monthly_cap: monthlyCap }, authHeader());
export const removeTeamMember = (userId) => axios.delete(`${API_URL}/team/members/${userId}`, authHeader());
export const leaveTeam = () => axios.post(`${API_URL}/team/leave`, null, authHeader());
export const getTeamUploads = () => axios.get(`${API_URL}/team/uploads`, authHeader());

export const getModelTransparency =() => axios.get(`${API_URL}/model-transparency`);

// No authHeader() — this is the one endpoint a logged-out stranger who
// scanned a QR code on a printed/forwarded report needs to reach.
export const verifyReport = (caseId) => axios.get(`${API_URL}/verify/${caseId}`);

export const downloadReport = (uploadId) =>
  axios.get(`${API_URL}/my-uploads/${uploadId}/report`, {
    ...authHeader(),
    responseType: 'blob',
  });

export const confirmVerdict = (uploadId, verdict) =>
  axios.post(`${API_URL}/my-uploads/${uploadId}/confirm`, { verdict }, authHeader());

export const changePassword = (currentPassword, newPassword) =>
  axios.post(
    `${API_URL}/me/change-password`,
    { current_password: currentPassword, new_password: newPassword },
    authHeader()
  );