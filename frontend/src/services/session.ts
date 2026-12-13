let controller = new AbortController();

export const sessionSignal = () => controller.signal;

export function endSession() {
  controller.abort();
  controller = new AbortController();
}
