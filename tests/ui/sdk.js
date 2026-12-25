export const host = {
  onEvent: () => () => {},
  request: (...args) => window.rpc(...args),
  state: {
    busyBySession: { get: () => ({}) },
    focusedSessionId: { get: () => window.sid },
    focusedSessionProfile: { get: () => "default" },
  },
};
export const useValue = (a) => a.get();
export const useComposerSession = () => ({
  sessionId: window.sid,
  storedSessionId: window.sid,
});
// The light fixture has no scheduler. The real ChatBar exercises the SDK query client.
export const queryClient = {};
export const useQuery = () => ({ data: [], refetch: () => {} });
export const writeClipboardText = (text) => navigator.clipboard.writeText(text);
