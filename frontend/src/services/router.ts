import { useState, useEffect, useCallback } from 'react';

type RouteListener = (path: string) => void;
const listeners: RouteListener[] = [];

function getNormalizedPath(): string {
  if (typeof window === 'undefined') return '/';
  const path = window.location.pathname;
  return path || '/';
}

export function navigate(to: string): void {
  if (typeof window === 'undefined') return;
  if (window.location.pathname !== to) {
    window.history.pushState({}, '', to);
    listeners.forEach((listener) => listener(to));
  }
}

export function useAppRouter() {
  const [currentPath, setCurrentPath] = useState<string>(getNormalizedPath());

  useEffect(() => {
    const handlePopState = () => {
      setCurrentPath(getNormalizedPath());
    };

    const handleInternalNav: RouteListener = (path) => {
      setCurrentPath(path);
    };

    listeners.push(handleInternalNav);
    window.addEventListener('popstate', handlePopState);

    return () => {
      const idx = listeners.indexOf(handleInternalNav);
      if (idx !== -1) listeners.splice(idx, 1);
      window.removeEventListener('popstate', handlePopState);
    };
  }, []);

  const nav = useCallback((to: string) => {
    navigate(to);
  }, []);

  return { currentPath, navigate: nav };
}
