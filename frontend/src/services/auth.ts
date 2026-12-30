import { api } from './api';
import type { AuthResponse, User, UserUsage } from '../types';

export const authService = {
  async register(name: string, email: string, password: string): Promise<AuthResponse> {
    const response = await api.post<AuthResponse>('/auth/register', {
      name,
      email,
      password,
    }, { headers: { 'X-Session-ID': 'new' } });
    return response.data;
  },

  async login(email: string, password: string): Promise<AuthResponse> {
    const response = await api.post<AuthResponse>('/auth/login', {
      email,
      password,
    }, { headers: { 'X-Session-ID': 'new' } });
    return response.data;
  },

  async logout(): Promise<void> {
    await api.post('/auth/logout', undefined, { timeout: 5000 });
  },

  async getMe(): Promise<User> {
    const response = await api.get<User>('/auth/me', { timeout: 15000 });
    return response.data;
  },

  async updateProfile(name: string): Promise<User> {
    const response = await api.put<User>('/auth/profile', { name });
    return response.data;
  },

  async changePassword(current_password: string, new_password: string): Promise<{ message: string; session_id: string }> {
    const response = await api.put<{ message: string; session_id: string }>('/auth/change-password', {
      current_password,
      new_password,
    });
    return response.data;
  },

  async forgotPassword(email: string): Promise<{ message: string; dev_reset_url?: string }> {
    const response = await api.post<{ message: string; dev_reset_url?: string }>('/auth/forgot-password', {
      email,
    });
    return response.data;
  },

  async resetPassword(token: string, new_password: string): Promise<{ message: string }> {
    const response = await api.post<{ message: string }>('/auth/reset-password', {
      token,
      new_password,
    });
    return response.data;
  },

  async resendVerification(): Promise<{ message: string; already_verified?: boolean; dev_verify_url?: string }> {
    const response = await api.post<{ message: string; already_verified?: boolean; dev_verify_url?: string }>(
      '/auth/resend-verification'
    );
    return response.data;
  },

  async verifyEmail(token: string): Promise<User> {
    const response = await api.post<User>('/auth/verify-email', { token });
    return response.data;
  },

  async getUsage(): Promise<UserUsage> {
    const response = await api.get<UserUsage>('/auth/usage');
    return response.data;
  },
};
