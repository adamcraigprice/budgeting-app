// On a phone the assistant and the search box cover the whole page, so Back closes them and the
// page is as it was. Covering the page adds one step to the browser's history (the same page; all
// it keeps is a mark); Back takes it away, and so do Close, Escape and a reload, so Back never
// needs a second press. dock.js and palette.js say when they cover the page and when they don't.
(() => {
  const PHONE = window.matchMedia("(max-width: 899px)");
  let shut = null; // closes what covers the page now
  let leaving = false; // this script's own step back

  const marked = () => Boolean(history.state && history.state.covered);

  function stepBack() {
    if (!marked()) return;
    leaving = true;
    history.back();
  }

  window.copiaCover = (close) => {
    if (!PHONE.matches) return;
    shut = close;
    if (!marked()) history.pushState({ covered: true }, "");
  };

  // In a moment, in case something else covers the page next: a question typed in the search box
  // opens the assistant.
  window.copiaUncover = (close) => {
    if (shut !== close) return;
    shut = null;
    setTimeout(() => {
      if (!shut) stepBack();
    }, 0);
  };

  window.addEventListener("popstate", (event) => {
    if (marked()) {
      if (!shut) stepBack(); // Forward, onto a step whose cover is closed
    } else if (shut || leaving) {
      event.stopImmediatePropagation(); // the page didn't change: nothing for htmx to restore
      leaving = false;
      const close = shut;
      shut = null;
      if (close) close();
    }
  });

  // A page loaded on such a step (reloaded, or Back from a link pressed there) starts uncovered.
  window.addEventListener("pageshow", () => {
    if (!shut) stepBack();
  });
})();
