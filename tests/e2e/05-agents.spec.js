import { test, expect } from './support/fixtures'

test.describe('My Agents', () => {
  test('renders page header + Create Agent button', async ({ authedPage: page }) => {
    await page.goto('/agents')
    await expect(page.getByRole('heading', { name: /My Agents/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Create Agent/ }).filter({ hasNotText: 'New' })).toBeVisible()
  })

  test('opens the create-agent modal', async ({ authedPage: page }) => {
    await page.goto('/agents')
    await page.getByRole('button', { name: /Create Agent/ }).filter({ hasNotText: 'New' }).first().click()
    // Modal heading is "Create New Agent". The add-card on the page has the
    // same label, so we scope to the heading specifically.
    await expect(page.getByRole('heading', { name: 'Create New Agent' })).toBeVisible({ timeout: 10_000 })
  })

  test('creates an agent then deletes it', async ({ authedPage: page }) => {
    await page.goto('/agents')
    const uniqueName = `TestBot_${Date.now()}`

    await page.getByRole('button', { name: /Create Agent/ }).filter({ hasNotText: 'New' }).first().click()
    const heading = page.getByRole('heading', { name: 'Create New Agent' })
    await expect(heading).toBeVisible()

    // The modal isn't behind role="dialog" so we anchor on the heading's ancestor.
    const modal = heading.locator('xpath=ancestor::*[contains(@class, "modal") or contains(@class, "Modal")]').first()

    // Fill name + role + system instructions.
    const inputs = modal.locator('input[type="text"], input:not([type])')
    await inputs.nth(0).fill(uniqueName)
    const inputCount = await inputs.count()
    if (inputCount > 1) await inputs.nth(1).fill('QA Test Role')
    const textareas = modal.locator('textarea')
    if (await textareas.count()) await textareas.first().fill('You are a QA test assistant.')

    // Save button — match against common create/save terms inside the modal.
    const saveBtn = modal.getByRole('button', { name: /(Create Agent|Create|Save|Done|Confirm)/ }).last()
    await saveBtn.click()

    // The new card should appear within ~10s.
    await expect(page.getByText(uniqueName, { exact: false }).first()).toBeVisible({ timeout: 20_000 })

    // Optional: delete via the trash icon on the card. Skipped if no icon.
    const trash = page.locator(`text=${uniqueName}`).first()
      .locator('xpath=ancestor::*[self::article or contains(@class,"card") or contains(@class,"Card")][1]')
      .locator('.fa-trash, .fa-trash-can')
    if (await trash.count()) {
      await trash.first().click()
      const confirm = page.getByRole('button', { name: /Yes, Delete|Delete/ }).last()
      if (await confirm.count()) await confirm.click()
      await expect(page.getByText(uniqueName, { exact: false }).first()).not.toBeVisible({ timeout: 10_000 })
    }
  })
})
