import { test, expect, sendChatMessage, waitForBubbleCount } from './support/fixtures'

test.describe('Consultation Agent (RAG)', () => {
  test('renders welcome stage with upload badge', async ({ authedPage: page }) => {
    await page.goto('/consultation-agent')
    await expect(page).toHaveURL(/consultation-agent/)
    // Upload badge ("Upload a document for consultation" or similar).
    await expect(page.locator('button:has(.fa-file-lines)').first()).toBeVisible()
    await expect(page.locator('textarea').first()).toBeVisible()
  })

  test('/knowledge-based is an alias for /consultation-agent', async ({ authedPage: page }) => {
    await page.goto('/knowledge-based')
    await expect(page.locator('button:has(.fa-file-lines)').first()).toBeVisible()
  })

  test('sends a query and gets a reply', async ({ authedPage: page }) => {
    await page.goto('/consultation-agent?new=1')
    await sendChatMessage(page, 'What is our policy on remote work?')
    await waitForBubbleCount(page, 2, { timeout: 120_000 })
  })

  test('upload modal opens from the badge', async ({ authedPage: page }) => {
    await page.goto('/consultation-agent?new=1')
    await page.locator('button:has(.fa-file-lines)').first().click()
    // Modal should appear — look for any dialog-like element. The modal renders
    // a "Scope" or "public/private" control. Match on common modal hooks.
    await expect(
      page.locator('[role="dialog"], [class*="modal" i], [class*="Modal"]').first(),
    ).toBeVisible({ timeout: 10_000 })
  })
})
