import api from './axios';

export const feedbackApi = {
  create: async (rating, comment) => (await api.post('/feedback/', { rating, comment })).data,
  mine: async () => (await api.get('/feedback/me')).data,
  summary: async () => (await api.get('/feedback/summary')).data,
};
