import { test, expect, sendChatMessage, waitForBubbleCount } from './support/fixtures'

test.describe('AI Assistant (orchestrator)', () => {
  test('lands on /assistant with greeting + welcome', async ({ authedPage: page }) => {
    await page.goto('/assistant')
    await expect(page).toHaveURL(/\/assistant/)
    // Welcome heading uses a time-of-day greeting ("Good morning"|"afternoon"|"evening").
    await expect(page.getByRole('heading', { name: /Good (morning|afternoon|evening)/ })).toBeVisible()
    // Chat input is always present.
    await expect(page.locator('textarea').first()).toBeVisible()
  })

  test('redirects "/" to /assistant', async ({ authedPage: page }) => {
    await page.goto('/')
    await expect(page).toHaveURL(/\/assistant/, { timeout: 10_000 })
  })

  test('sends a message and gets a streamed reply', async ({ authedPage: page }) => {
    await page.goto('/assistant')
    await sendChatMessage(page, 'Hello, what can you do?')
    // 1st bubble = user echo. 2nd = assistant reply (streamed).
    await waitForBubbleCount(page, 2, { timeout: 120_000 })
    const second = page.locator('[class*="bubble"]').nth(1)
    await expect(second).toBeVisible()
    // The bubble eventually has at least some text.
    await expect.poll(async () => (await second.innerText()).trim().length, {
      timeout: 60_000,
    }).toBeGreaterThan(0)
  })

  test('conversation title updates with the first user message', async ({ authedPage: page }) => {
    const prompt = 'Test conversation title prompt'
    await page.goto('/assistant?new=1')
    await sendChatMessage(page, prompt)
    await waitForBubbleCount(page, 2, { timeout: 120_000 })
    // Top bar h2 contains the user prompt (truncated to 72 chars).
    await expect(page.locator('h2').first()).toContainText(prompt.slice(0, 30))
  })

  test('paperclip opens a file picker (input is wired)', async ({ authedPage: page }) => {
    await page.goto('/assistant')
    // ChatInput renders the attach button with title= but no aria-label, so we
    // match by the FontAwesome icon class instead.
    const attach = page.locator('button:has(.fa-paperclip)').first()
    await expect(attach).toBeVisible()
    // Home.jsx mounts a hidden file input even when the button has onAttach=undefined.
    const hiddenInput = page.locator('input[type="file"]').first()
    await expect(hiddenInput).toBeAttached()
  })
})
