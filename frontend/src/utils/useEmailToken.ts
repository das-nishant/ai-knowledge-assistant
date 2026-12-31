import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

// Keep the credential only for the mounted form, including validation retries.
export function useEmailToken() {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => new URLSearchParams(search).get('token') ?? '');

  useEffect(() => {
    const params = new URLSearchParams(search);
    if (!params.has('token')) return;
    params.delete('token');
    navigate({ pathname, search: params.toString(), hash }, { replace: true });
  }, [hash, navigate, pathname, search]);

  return token;
}
