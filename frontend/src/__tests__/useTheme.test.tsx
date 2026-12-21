import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useTheme } from '../components/useTheme';

afterEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.theme;
  vi.unstubAllGlobals();
});

it('persists an explicit theme across mounts', () => {
  const first = renderHook(() => useTheme());
  act(() => first.result.current[1]('dark'));
  expect(document.documentElement.dataset.theme).toBe('dark');
  first.unmount();
  const second = renderHook(() => useTheme());
  expect(second.result.current[0]).toBe('dark');
  expect(document.documentElement.dataset.theme).toBe('dark');
  second.unmount();
});

it('follows system changes until a theme is selected', () => {
  const media = new EventTarget() as EventTarget & { matches: boolean };
  media.matches = false;
  vi.stubGlobal('matchMedia', vi.fn(() => media));
  const theme = renderHook(() => useTheme());
  expect(document.documentElement.dataset.theme).toBe('light');
  media.matches = true;
  act(() => { media.dispatchEvent(new Event('change')); });
  expect(document.documentElement.dataset.theme).toBe('dark');
  act(() => theme.result.current[1]('light'));
  act(() => { media.dispatchEvent(new Event('change')); });
  expect(document.documentElement.dataset.theme).toBe('light');
  theme.unmount();
});
