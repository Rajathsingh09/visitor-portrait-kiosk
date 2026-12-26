# Visitor kiosk screen flow

This handoff follows the seven-screen meeting whiteboard and visitor walkthrough. The frontend artist owns layout, visual treatment, and animation. The shared direction is paper on screen, with clean square or rectangular panels, diagonal reveals, and sheet or clipboard movement.

## Screen 1 · Welcome and live camera

Show a large square split diagonally. The upper section shows the live camera feed. The lower section fades into part of a saved sketch example. The main **Capture photo** action opens Screen 2. Suggested alternative label is **Start portrait**, since the shutter is on Screen 2.

Camera access begins here for the live feed. The saved sketch remains an example until Gemini creates a visitor portrait later in the flow.

## Screen 2 · Set up and capture

- The visitor chooses **A4, A5, or A6**, **portrait or landscape**, and **single or group**. The initial selection is A6. They load the selected sheet size with the long edge parallel to the plotter base. The camera preview shows the framing in the selected drawing orientation.
- **Take photo** starts a **five-second countdown** with a translucent number centered over the live feed. Check the captured image locally. A usable photo advances to Screen 3. A rejected photo stays on Screen 2 and shows the reason and a **Retake photo** button. The check runs before any Gemini request.
- The right-pointing slider is a visual placeholder on this screen. The bottom slider is out of scope for this walkthrough.
- Carry the paper, orientation, and subject selection forward with the captured photo. The proposed retake behavior is to reopen Screen 2 with those settings prefilled. If the visitor changes them and takes a new photo, that capture becomes the basis for the following screens.

## Screen 3 · Review the photo and browse styles

Show the captured photo and a **Retake photo** action. The small right slider opens a style picker inside Screen 3.

1. A square divided diagonally offers **Simple** on top and **Complex** below. Simple contains One line, Crosshatching, Word Sketch and Clean contours. The other nine styles are Complex. Show an estimated duration on each card.
2. Selecting either level drops a sheet like a clipboard to reveal its style grid. Style cards are browsable right to left and display the sketch and its name.
3. The grid and artwork examples reflect the chosen paper, orientation, and solo or group setup. Use saved examples. Where a matching example is pending, label the example clearly.
4. Selecting a style advances to Screen 4. Both levels follow the same interaction.

## Screen 4 · Customize and confirm

Show the visitor photo in one half of the diagonal and a saved **style example** in the other half. Reveal only the controls relevant to the chosen style. Word sketching asks for the text used within the portrait. An optional caption is separate and can be placed at the **left**, **right**, **top**, or **bottom**. Apply the 20-character limit to each text field when present.

The on-screen keyboard is English-only for both text fields. The drawing keeps the locked 70% fit when adding a caption. The caption must also fit within the printable margins. Placement and text direction for side captions need visual review.

**Generate** opens a confirmation popup. Show the selected style, the selected sheet, and an approximate drawing-time range. The popup can also confirm the matching paper is loaded and the area is ready. Dismissing it returns to customization. Until the visitor confirms, they can navigate back to Screen 2 and retake the photo. After confirmation, the job is committed and the paid Gemini request begins.

## After confirmation · Screens 5–7

| Screen | Visitor-facing state | Backend behavior |
| --- | --- | --- |
| 5 | Creating your sketch | Generate the selected style once, prepare the fitted SVG, and simulate it using the active NextDraw settings. |
| 6 | Drawing dashboard | Show the fitted pen preview and the updated drawing estimate. When the original Gemini artwork is available, give the visitor a separate view. Once the SVG passes validation, start the plot automatically when the machine is available. Show waiting status if another job owns the plotter. |
| 7 | Finished | Confirm the sheet is ready, offer the SVG, and provide a way to start a new session. Show measured experience, generation, and plot timings when available. |

A committed job uses the separate pause and recovery flow for hardware interruptions. Once the illustration is saved, recovery uses that artwork without the original photo. The kiosk clears finished files after 30 minutes and failed or interrupted files after 24 hours. Cancellation clears files as soon as the worker releases them.

## Timing before and after generation

- **Before Generate.** Quote a range from completed jobs or saved SVG simulations for comparable style, paper size, orientation, and subject count. Follow the available evidence and use a broad range when data is sparse. Show any existing queue wait separately.
- **After generation.** Use the final SVG, including any caption, and the current NextDraw settings to calculate the job-specific estimate. Start preparing the preview as soon as the paths are ready.
- **After drawing.** Record the actual runtime with the style, paper, orientation, and subject count. Update future ranges using comparable completed jobs so one unusual run has limited influence. Keep timings for generation and drawing separately.

## Physical acceptance

Review caption direction and legibility, pen changes, the warm-up tab and job recovery on the target device with a supervised print.
