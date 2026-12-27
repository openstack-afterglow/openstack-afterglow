# Local verification

- Base: `c8961515f`. Frontend dev server on loopback, tutorial mock profile, Korean, dark theme, headless Chromium with a temporary profile; no real API requests or provisioned resources. One existing mock instance was temporarily given four GPUs to exercise checkbox layout; the fixture was restored.
- At 390×844 and 458×958 CSS pixels, the first visit opened the notice and reload collapsed it. The default time scale covered six hours; the sticky toolbar met the 44px minimum and stayed immediately below the console header. Search filtered the lanes and was preserved when the sheet was reopened. The help sheet opened independently.
- CDP touch gestures scrolled the time axis on a swipe without opening a booking, and a hold followed by a drag opened the booking with the chosen start/end. The dialog filled the viewport; actions stayed at the bottom while scrolling; the four-device checklist stayed operable with 44px-high labels.
- At 768 and 1280 CSS pixels the schedule retained its existing three-column grid. Not a pixel-by-pixel desktop comparison. Physical phones, Safari and live booking submission were not tested.
- Captures: `/tmp/ag-mobile-ref/{390,458}-{initial,schedule,filters,help,booking,booking-gpus}.png`.
