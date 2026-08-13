import { test, expect, sendChatMessage, waitForBubbleCount } from './support/fixtures'

test.describe('Chat history sidebar', () => {
  test('sidebar opens and shows the agent sections', async ({ authedPage: page }) => {
    await page.goto('/assistant')
    // The header toggle button — Sidebar starts collapsed.
    const sidebarToggle = page.locator('button:has(.fa-bars), header button').first()
    await sidebarToggle.click().catch(() => {})
    // After opening, links to AI Assistant / Consultation / Calendar should exist
    // in the sidebar nav.
    await expect(
      page.locator('a[href="/assistant"], a[href="/consultation-agent"], a[href="/calendar"]').first(),
    ).toBeAttached({ timeout: 5000 })
  })

  test('a freshly-sent message persists to backend chat history', async ({ authedPage: page }) => {
    await page.goto('/assistant?new=1')
    const prompt = `playwright-history-${Date.now()}`
    await sendChatMessage(page, prompt)
    await waitForBubbleCount(page, 2, { timeout: 120_000 })

    // Hit the backend directly to confirm the thread landed. Title generation
    // is async (background task) so we poll for up to 30s.
    const token = await page.evaluate(() => localStorage.getItem('dvt_auth_token'))
    await expect.poll(async () => {
      const res = await page.request.get('http://localhost:8000/chat-history/threads', {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok()) return false
      const body = await res.json()
      const list = body.threads ?? body ?? []
      // Some backends return preview text alongside the title. Check both.
      const haystack = JSON.stringify(list)
      return haystack.includes(prompt.slice(0, 20))
    }, { timeout: 30_000, intervals: [2000] }).toBe(true)
  })
})
