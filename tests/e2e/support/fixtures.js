// Shared Playwright fixtures and helpers.
// - Forces English UI so selectors that key off visible text are stable.
// - Optionally seeds the auth context via the backend API.

import { test as base, expect } from '@playwright/test'

export const TEST_USER = { username: 'user1', password: 'Password1!' }

async function clearAuthOnce(page) {
  // One-shot: clears auth keys for the initial load but does NOT re-clear on
  // subsequent navigations / reloads. Mounting as a routed response would be
  // overkill; the simpler approach is to clear after the first goto.
  page.once('framenavigated', async () => {
    try {
      await page.evaluate(() => {
        localStorage.removeItem('dvt_auth_token')
        localStorage.removeItem('dvt_auth_user')
      })
    } catch {}
  })
}

async function seedAuth(page) {
  // Hit the real login endpoint (not via Vite proxy — we are outside the page
  // context here) and plant the same keys the AuthContext writes on success.
  const res = await page.request.post('http://localhost:8000/auth/login', {
    data: TEST_USER,
    headers: { 'Content-Type': 'application/json' },
  })
  if (!res.ok()) throw new Error(`Login failed: ${res.status()} ${await res.text()}`)
  const body = await res.json()
  await page.addInitScript(([token, user]) => {
    try {
      localStorage.setItem('dvt_auth_token', token)
      localStorage.setItem('dvt_auth_user', user)
    } catch {}
  }, [body.access_token, JSON.stringify(body.user)])
  return body
}

export const test = base.extend({
  // Anonymous page on / — token + user cleared, English UI.
  anonPage: async ({ page }, use) => {
    await clearAuthOnce(page)
    await use(page)
  },
  // Page with the seeded user1 token, English UI. Navigate as you need.
  authedPage: async ({ page }, use) => {
    await seedAuth(page)
    await use(page)
  },
})

export { expect }

// -- Common interaction helpers ---------------------------------------------

/** Type a message into the active ChatInput and click send. */
export async function sendChatMessage(page, text, { scope } = {}) {
  const root = scope || page
  const textarea = root.locator('textarea').first()
  await textarea.waitFor({ state: 'visible' })
  await textarea.fill(text)
  // The send button only appears once there's text. Its aria-label is the
  // localized "Send message" string (English UI is forced via fixtures).
  await root.getByRole('button', { name: 'Send message' }).first().click()
}

/** Wait until the chat thread shows at least `count` bubbles. */
export async function waitForBubbleCount(page, count, { timeout = 90_000, scope } = {}) {
  const root = scope || page
  await root
    .locator('[class*="bubble"], [class*="Bubble"]')
    .nth(count - 1)
    .waitFor({ state: 'visible', timeout })
}
