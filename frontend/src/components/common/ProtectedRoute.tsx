import React from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { useAuthStore } from '../../store/authStore';

export const ProtectedRoute: React.FC = () => {
  const { isAuthenticated, profileCheck, checkAuth, logout } = useAuthStore();

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  if (profileCheck === 'pending') {
    return <p role="status" className="p-6">Checking your session...</p>;
  }

  if (profileCheck === 'failed') {
    return (
      <main className="mx-auto max-w-md space-y-4 px-6 py-16">
        <h1 role="alert" className="text-xl font-semibold">We could not check your session.</h1>
        <p>Check your connection and try again. Your sign-in details are still saved.</p>
        <button className="rounded-lg bg-blue-600 px-4 py-2 text-white" onClick={checkAuth}>Retry</button>
        <button className="ml-4 underline" onClick={logout}>Sign out</button>
      </main>
    );
  }

  return <Outlet />;
};
