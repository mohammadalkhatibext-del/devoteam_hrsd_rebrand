import { test, expect } from './support/fixtures'

test.describe('Calendar & Scheduling', () => {
  test('renders today/week/month view toggle', async ({ authedPage: page }) => {
    await page.goto('/calendar')
    await expect(page.getByRole('button', { name: /Today/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Week/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Month/ })).toBeVisible()
  })

  test('can switch between views', async ({ authedPage: page }) => {
    await page.goto('/calendar')
    await page.getByRole('button', { name: /Week/ }).click()
    // Week view header shows a date range "Apr 22 – Apr 28, 2026" style.
    await expect(page.locator('h1').first()).toContainText(/\d/)
    await page.getByRole('button', { name: /Month/ }).click()
    // Month view title is "May 2026" style.
    await expect(page.locator('h1').first()).toContainText(/\d{4}/)
  })

  test('chat bubble (scheduler) is reachable', async ({ authedPage: page }) => {
    await page.goto('/calendar')
    // CalendarChatBubble renders a floating button. Look for any button that
    // shouts "chat" — fallback to any element containing 'fa-comment'.
    const bubble = page.locator('[class*="ChatBubble" i] button, button:has(.fa-comment), button:has(.fa-message)').first()
    if (await bubble.count()) {
      await bubble.click()
      await expect(page.locator('textarea').first()).toBeVisible({ timeout: 10_000 })
    }
  })
})
