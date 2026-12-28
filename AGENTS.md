# Z7 C 3.80 card extensions

Read README.md and docs/SIDELOADING.md for build and validation. Keep firmware, generated artifacts, dumps, keys and camera captures private. Preserve component licenses and attribution. Use the independent QEMU checkout when running the emulator. Record the scope of tests and distinguish instrumented QEMU observations from physical-camera results.

## Required reading for UI work

- Before investigating, designing, implementing or testing UI changes, follow the [stock UI style and verification rules](docs/UI_STYLE.md). Identify the original screen, widget and assets first. Preserve stock styling and use the closest stock bitmap as the template for any missing variant. Do not invent icons or layouts.
- For custom controls, shortcuts, Fn buttons or button-and-dial actions, follow the [custom controls investigation](../reports/Z7_CUSTOM_CONTROLS.md). Verify both f2 assignment and use during shooting. An example such as Fn1 does not authorize hardwiring the button or adding a separate binding switch.
- For i menu items, f1 customization or dial selection, follow the [i menu investigation](../reports/Z7_I_MENU.md). Test direct dial operation on the grid and the OK selection page separately.
- When both paths apply, read both reports and capture each path independently. Investigate uncovered stock behavior before implementation and update the relevant report. GPT models must use the GPT6 Luna subagent to inspect images.

## Custom Settings menu badges

- Treat category and item numbers as bitmap resources. Check the stock atlas descriptors and the native row renderer before choosing an ID. Stock numbering is not always contiguous. For example, the original a14 badge is resource `0xB2E`.
- If the stock atlas lacks a badge, draw a matching grayscale mask and include it in `Z7APP.BIN`. Validate its resource ID, descriptor, and lookup path. Give each numbered row its own resource in the native number widget (slot 3) and set the native color style. Keep the translated title separate from the number graphic.
- Use the stock 36×36 d bitmaps as the numbered badge templates and preserve every digit pixel. The d1 letter spans 24 px including its ascender, its bowl spans 18 px, and the numeral spans 36 px. Replace the full letter field (columns 0–13 and rows 12–35, zero-based and inclusive). Column 13 contains the edge of the stock d's upright stroke. Stock d1–d10 are `0x755–0x75E`, and d11–d13 are `0xECC–0xECE`.
- Copy the native star mask from stock starred d1 (`0x797`, columns 0–12 and rows 0–11). Compare the actual preference to its default and use the starred bitmap in the same number widget. Keep both variants of h1–h13 in source and link the variants for the active rows into `Z7APP.BIN`.
- Match the stock item row flags and right value widget (slot 0). Native resources `0xD1`, `0xD2`, and `0xD7` are OFF, ON, and two dashes. Use ON/OFF for switches. For the focal length and AF-ON settings, use OFF for their disabled choice and two dashes otherwise. The framing grid status uses 72×36 assets for the three sizes and the native OFF when disabled. Check the bitmap descriptors against stock before treating a resource as module-owned.
- Check both the parent category list and the child list in Simplified Chinese QEMU. Navigate with native keys, drain the input queue, and inspect the rendered frames after redraw. A correct page ID or text resource alone cannot detect a repeated, missing, or clipped bitmap.
- Check the rendered glyphs in new translations as well. The stock Simplified Chinese font omits some common characters, including 「样」, and substitutes a circle for a missing outline.
- Check the Project Notice in Simplified Chinese. Display `NOTICE_URL` in the stock font using two text fields, with the second line starting at the repository name. Preserve the URL casing and check both blank lines and any missing glyphs in QEMU.
- Keep the h category entry, its bitmap and the Project Notice in EG. Verify that the no-card h page opens the notice, and that a loaded module adds h1–h6 while resolving the same resident notice.
