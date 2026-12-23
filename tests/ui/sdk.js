export const host = {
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
