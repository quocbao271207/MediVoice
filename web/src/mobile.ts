import "./styles/mobile.css";

// iPad in desktop mode reports a Mac user agent. Leave desktop history alone.
export const appleTouch = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

if (appleTouch) {
  // WebKit decides whether a touch is a history gesture when it starts.
  // Only reserve the very edge. Keep taps on controls, scrolling and text editing.
  document.addEventListener("touchstart", event => {
    if (!event.cancelable || event.touches.length !== 1) return;
    const x = event.touches[0].clientX;
    if (x > 16 && x < document.documentElement.clientWidth - 16) return;
    if (event.target instanceof Element &&
        event.target.closest('button, a, input, select, textarea, [contenteditable="true"], [role="button"]')) return;
    event.preventDefault();
  }, { passive: false, capture: true });
}
