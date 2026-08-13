import { test, expect } from './support/fixtures'

test.describe('Routing & 404', () => {
  test('unknown route renders the NotFound page', async ({ authedPage: page }) => {
    await page.goto('/this-route-does-not-exist-xyz')
    // NotFound.jsx should render something — at minimum, a "404" string or a
    // link back to /assistant. We don't lock the wording, just confirm we
    // don't crash and we don't render any of the known agent surfaces.
    const body = await page.locator('body').innerText()
    expect(body.length).toBeGreaterThan(0)
    await expect(page.locator('textarea')).toHaveCount(0)
  })

  test('/search route loads (placeholder OK)', async ({ authedPage: page }) => {
    await page.goto('/search')
    await expect(page.locator('body')).toBeVisible()
  })
})
