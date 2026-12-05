// Interact with the same draft + confirm flow as a person, including error recovery.
export async function selectViewerTrack(page, track) {
  await page.locator('#mapPickerOpen').click();
  await page.locator('#mapPickerSearch').fill(track);
  await page.locator(`[data-picker-track="${track}"]`).click();
  await page.locator('#mapPickerConfirm').click();
}
