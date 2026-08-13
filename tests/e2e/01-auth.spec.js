import { test, expect } from './support/fixtures'

test.describe('Auth', () => {
  test('shows the login form on a fresh visit', async ({ anonPage: page }) => {
    await page.goto('/')
    await expect(page.getByText('AI Executive Office', { exact: false })).toBeVisible()
    await expect(page.getByPlaceholder('Enter your username')).toBeVisible()
    await expect(page.getByPlaceholder('Enter your password')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Sign In', exact: true })).toBeVisible()
  })

  test('rejects bad credentials with an inline error', async ({ anonPage: page }) => {
    await page.goto('/')
    await page.getByPlaceholder('Enter your username').fill('user1')
    await page.getByPlaceholder('Enter your password').fill('wrong-password')
    await page.getByRole('button', { name: 'Sign In', exact: true }).click()
    // AuthContext surfaces detail or a generic message; UI does not strictly
    // include the word "error" — match on the inline error message body.
    await expect(page.getByText(/invalid|incorrect|wrong|fail|denied|incorrect/i).first())
      .toBeVisible({ timeout: 10_000 })
    await expect(page.getByPlaceholder('Enter your username')).toBeVisible()
  })

  test('logs in successfully and lands on /assistant', async ({ anonPage: page }) => {
    await page.goto('/')
    await page.getByPlaceholder('Enter your username').fill('user1')
    await page.getByPlaceholder('Enter your password').fill('Password1!')
    await page.getByRole('button', { name: 'Sign In', exact: true }).click()
    await expect.poll(
      () => page.evaluate(() => !!localStorage.getItem('dvt_auth_token')),
      { timeout: 10_000 },
    ).toBeTruthy()
    await expect(page).toHaveURL(/\/assistant/, { timeout: 10_000 })
  })

  test('SSO shortcut logs in as user1', async ({ anonPage: page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /Sign in with SSO/i }).click()
    await expect.poll(
      () => page.evaluate(() => !!localStorage.getItem('dvt_auth_token')),
      { timeout: 10_000 },
    ).toBeTruthy()
  })

  test('JWT persists across reload', async ({ anonPage: page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /Sign in with SSO/i }).click()
    await page.waitForURL(/\/assistant/, { timeout: 10_000 })
    await page.reload()
    await expect(page.getByPlaceholder('Enter your username')).not.toBeVisible({ timeout: 3000 })
  })

  test('clearing token returns user to login on reload', async ({ anonPage: page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /Sign in with SSO/i }).click()
    await page.waitForURL(/\/assistant/, { timeout: 10_000 })
    await page.evaluate(() => {
      localStorage.removeItem('dvt_auth_token')
      localStorage.removeItem('dvt_auth_user')
    })
    await page.reload()
    await expect(page.getByPlaceholder('Enter your username')).toBeVisible({ timeout: 10_000 })
  })
})
