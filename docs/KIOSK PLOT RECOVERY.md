# Kiosk plot recovery

## What the A4 black pass showed

The first Python process ended without saving a pause record. The arm still had its motor position, which matched a pen-up move immediately before stroke 9,610. This allowed a one-off recovery. After a later power cut, the driver saved progress at 34,156.922 mm of pen-down travel. The controller lost its home reference and the 8511 needed to re-home before continuing.

## What the kiosk should do

- Save the exact plot SVG, artwork ID, paper layout, pass number, and plotter settings before sending the first move. Keep this record with each job.
- Run plotting in a local worker owned by the job controller. The touchscreen can reconnect and display the current job while the worker continues.
- Save progress after the controller confirms a completed stroke or batch. Keep the last verified progress record when logging an interruption. Save the driver’s resume SVG separately when it provides one.
- Treat a pause, USB loss, worker exit, and power loss as separate events. Recover the job from disk and show the operator what happened. Confirm the original sheet and its registration before resuming. Restore the machine origin through supported homing when it was lost.
- Offer **Resume** when the checkpoint and registration are valid. Offer **Restart on fresh paper** and **Cancel** when the stop point or alignment is uncertain. Reuse the exact saved SVG for resume or restart. For a layered job, keep the current pen pass in the recovery record.
- Reuse approved SVGs and previews for gallery cards and repeat style trials. Call Gemini when the operator or visitor requests a new illustration.

## Acceptance checks for the kiosk

Use a separate test sheet to verify a physical pause, a USB disconnect, a worker exit, and a power cut. Confirm that the UI reports each interruption, the queue retains a single copy of the job, and a resumed plot lines up with the marks already on paper. Check that reprinting an existing drawing and resizing it generate zero new Gemini requests.
